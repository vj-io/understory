"""Build a region pack: screening rasters, map overlays and a satellite basemap for one region.

    python scripts/build_region_pack.py --region kodagu [--refresh]

Rasters are large and git-ignored; MANIFEST.json, overlays/ and basemap/ are committed. So the usual run finds a
manifest but no rasters: it downloads them again and stops if any pixel differs from what the manifest records.
`--refresh` accepts new source data and rebuilds everything.

Pixels are compared, not file bytes: the same raster compressed by another GDAL build is a different file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import numpy as np
import rasterio
import yaml
from PIL import Image
from pystac_client import Client
from rasterio.enums import Resampling
from rasterio.transform import Affine, from_bounds, from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window
from rasterio.windows import from_bounds as window_from_bounds
from shapely.geometry import box, shape
from shapely.ops import unary_union
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from understory.eo.sources import GDAL_ENV, latest_season

MERCATOR_HALF = 20037508.342789244
TILE_ZOOM = 14              # native zoom of the forest tiles, about 9.5 m per pixel
TILE_CONNECTIONS = 8        # agreed limit for the tile service
MARGIN_DEG = 0.01           # about 1 km: a plot centred inside the box may reach over its edge
OVERLAY_PX = 2048           # longest side
BASEMAP_ZOOMS = range(8, 14)
BASEMAP_GAMMA = 0.7         # brightens dark canopy so that fields and roads can be told apart; a backdrop, not evidence
BASEMAP_EMPTY = (38, 46, 40)     # where no scene reaches, at the outer edge of the lowest zooms

# id of the layer in region.yaml -> where it comes from and how it is drawn.
LAYERS = {
    "jrc_gfc2020_v3": {
        "source": "jrc_gfc2020", "version": "GFC2020 V3 (Global Forest Watch v2020.3)",
        "label": "EU forest map 2020 (JRC GFC2020 V3)", "rgba": (22, 120, 60, 165), "rule": "half",
        "attribution": "EU forest map: JRC Global Forest Cover 2020 V3, European Commission Joint Research Centre, "
                       "via Global Forest Watch (CC BY 4.0)"},
    "esa_worldcover_2020_tree": {
        "source": "esa_worldcover_2020", "version": "v100 (2020)",
        "label": "Tree cover 2020 (ESA WorldCover)", "rgba": (150, 205, 110, 150), "rule": "half",
        "attribution": "Tree cover: © ESA WorldCover project 2020, contains modified Copernicus Sentinel data (2020) "
                       "processed by the ESA WorldCover consortium (CC BY 4.0)"},
    "umd_gfc_v1_13_lossyear": {
        "source": "umd_gfc", "version": "GFC-2025 v1.13",
        "label": "Tree cover loss after 2020 (UMD GFC v1.13)", "rgba": (214, 32, 32, 215), "rule": "any",
        "attribution": "Tree cover loss: Hansen/UMD/Google/USGS/NASA, Global Forest Change v1.13 (CC BY 4.0)"},
}


def layer_specs(region: dict) -> list[dict]:
    """Every raster the region needs: its layer id, file, and the cell values that count."""
    s = region["screening_layers"]
    loss = s["tree_cover_loss"]["primary"]
    return [s["forest_2020"]["primary"], s["forest_2020"]["fallback"],
            loss | {"forest_values": list(range(loss["first_year_code"], 256))}]


def pixels_sha256(path: Path) -> str:
    with rasterio.open(path) as src:
        head = json.dumps([src.crs.to_string(), src.width, src.height, [round(v, 9) for v in src.transform[:6]]])
        return hashlib.sha256(head.encode() + src.read(1).tobytes()).hexdigest()


# ---------------------------------------------------------------- rasters ----

def tile_xy(lon: float, lat: float, z: int) -> tuple[float, float]:
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def tile_range(bbox, z: int) -> tuple[range, range]:
    (x0, y1), (x1, y0) = tile_xy(bbox[0], bbox[1], z), tile_xy(bbox[2], bbox[3], z)
    return range(int(x0), int(x1) + 1), range(int(y0), int(y1) + 1)


def tile_origin(x: int, y: int, z: int) -> tuple[float, float, float]:
    """(left, top, pixel size) of a 256 px tile, in Web Mercator metres."""
    size = 2 * MERCATOR_HALF / 2 ** z
    return x * size - MERCATOR_HALF, MERCATOR_HALF - y * size, size / 256


@retry(stop=stop_after_attempt(5), wait=wait_exponential_jitter(initial=1, max=20), reraise=True)
def fetch_tile(client: httpx.Client, url: str, path: Path) -> np.ndarray:
    """Forest mask of one tile. Empty tiles (open sea, desert) come back as 200 and fully transparent, so any other
    status is a failure and never means "no forest"."""
    if not path.exists():
        r = client.get(url)
        r.raise_for_status()
        path.write_bytes(r.content)
    try:
        with Image.open(path) as img:
            if (img.mode, img.size) != ("RGBA", (256, 256)):
                raise ValueError(f"not a map tile: {img.mode} {img.size} from {url}")
            return np.asarray(img)[..., 3] > 0
    except Exception:
        path.unlink()       # do not keep a broken tile for the next attempt
        raise


def fetch_tiles(url: str, bbox, out: Path) -> dict:
    xs, ys = tile_range(bbox, TILE_ZOOM)
    cache = out.parent / ".tiles" / out.stem
    cache.mkdir(parents=True, exist_ok=True)
    grid = np.zeros((len(ys) * 256, len(xs) * 256), "uint8")
    jobs = [(x, y) for x in xs for y in ys]
    with httpx.Client(timeout=30, limits=httpx.Limits(max_connections=TILE_CONNECTIONS)) as client, \
            ThreadPoolExecutor(TILE_CONNECTIONS) as pool:
        futures = {pool.submit(fetch_tile, client, url.format(z=TILE_ZOOM, x=x, y=y), cache / f"{x}_{y}.png"): (x, y)
                   for x, y in jobs}
        missing = []
        for n, (f, (x, y)) in enumerate(futures.items(), 1):
            if f.exception():
                missing.append(f"{x}/{y}: {f.exception()!r}")
                continue
            r, c = (y - ys[0]) * 256, (x - xs[0]) * 256
            grid[r:r + 256, c:c + 256] = f.result()
            if n % 200 == 0:
                print(f"  {n} of {len(jobs)} tiles", flush=True)
    if missing:
        sys.exit(f"{len(missing)} of {len(jobs)} tiles could not be read, nothing written. First: {missing[0]}\n"
                 "Run again: tiles already fetched are kept.")
    left, top, res = tile_origin(xs[0], ys[0], TILE_ZOOM)
    write_raster(out, grid, "EPSG:3857", from_origin(left, top, res, res), nbits=1)
    shutil.rmtree(cache)
    return {"tiles": len(jobs), "zoom": TILE_ZOOM}


def fetch_cog(url: str, bbox, out: Path) -> dict:
    with rasterio.Env(**GDAL_ENV), rasterio.open(url) as src:
        wanted = window_from_bounds(bbox[0] - MARGIN_DEG, bbox[1] - MARGIN_DEG, bbox[2] + MARGIN_DEG,
                                    bbox[3] + MARGIN_DEG, src.transform)
        w = wanted.intersection(Window(0, 0, src.width, src.height)).round_offsets().round_lengths()
        write_raster(out, src.read(1, window=w), src.crs, src.window_transform(w))
    return {}


def write_raster(path: Path, data: np.ndarray, crs, transform: Affine, **extra) -> None:
    with rasterio.open(path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1], count=1, dtype="uint8",
                       crs=crs, transform=transform, compress="deflate", tiled=True, blockxsize=256, blockysize=256,
                       **extra) as dst:
        dst.write(data, 1)


def build_raster(spec: dict, region: dict, folder: Path, known: dict | None, refresh: bool) -> dict:
    """Manifest entry of a raster, downloading it unless the file on disk already has the recorded pixels."""
    layer, path = LAYERS[spec["id"]], folder / spec["file"]
    if known and not refresh and path.exists() and pixels_sha256(path) == known["pixels_sha256"]:
        print(f"{spec['id']}: up to date")
        return known
    url = region["sources"][layer["source"]]
    print(f"{spec['id']}: downloading", flush=True)
    path.parent.mkdir(exist_ok=True)
    new = path.with_suffix(".new.tif")
    extra = (fetch_tiles if "{z}" in url else fetch_cog)(url, region["bbox"], new)
    pixels = pixels_sha256(new)
    if known and not refresh and pixels != known["pixels_sha256"]:
        new.unlink()
        sys.exit(f"{spec['id']}: the source no longer matches MANIFEST.json (recorded {known['retrieved']}). "
                 "Screening results would change. Run with --refresh to accept the new data.")
    new.replace(path)
    return known if known and pixels == known["pixels_sha256"] else describe(spec, path, url, pixels) | extra


def describe(spec: dict, path: Path, url: str, pixels: str) -> dict:
    layer = LAYERS[spec["id"]]
    with rasterio.open(path) as src:
        counted = float(np.isin(src.read(1), spec["forest_values"]).mean())
        return {"id": spec["id"], "file": spec["file"], "source_url": url, "version": layer["version"],
                "retrieved": datetime.now(UTC).date().isoformat(), "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "pixels_sha256": pixels,
                "crs": src.crs.to_string(), "size_px": [src.width, src.height],
                "share_of_counted_cells": round(counted, 4), "attribution": layer["attribution"]}


# ---------------------------------------------------------------- overlays ----

def build_overlay(spec: dict, region: dict, folder: Path) -> dict:
    """One flat-colour PNG over the bounding box. Its rows are evenly spaced in Web Mercator, as the map needs."""
    layer, out = LAYERS[spec["id"]], folder / "overlays" / f"{spec['id']}.png"
    out.parent.mkdir(exist_ok=True)
    bounds = transform_bounds("EPSG:4326", "EPSG:3857", *region["bbox"])
    width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
    scale = OVERLAY_PX / max(width, height)
    w, h = round(width * scale), round(height * scale)
    share = np.zeros((h, w), "uint8")
    with rasterio.open(folder / spec["file"]) as src:
        mask = np.isin(src.read(1), spec["forest_values"]).astype("uint8") * 255
        # Loss patches can be smaller than an overlay pixel: any loss in a pixel is drawn. Forest needs half of it.
        reproject(mask, share, src_transform=src.transform, src_crs=src.crs, dst_transform=from_bounds(*bounds, w, h),
                  dst_crs="EPSG:3857", resampling=Resampling.max if layer["rule"] == "any" else Resampling.average)
    drawn = share > 0 if layer["rule"] == "any" else share >= 128
    img = Image.fromarray(drawn.astype("uint8"), "P")
    img.putpalette([0, 0, 0, *layer["rgba"][:3]])
    img.save(out, optimize=True, bits=1, transparency=bytes([0, layer["rgba"][3]]))
    return {"id": spec["id"], "label": layer["label"], "bounds": region["bbox"],
            "file": out.relative_to(folder).as_posix(), "rgba": layer["rgba"], "size_px": [w, h],
            "bytes": out.stat().st_size}


# ---------------------------------------------------------------- basemap ----

def mosaic_scenes(region: dict) -> list:
    """The scenes of one overpass, so there is one date and one light: the clearest day of the latest complete dry
    season on which the scenes cover the whole box."""
    s2, dry = region["sentinel2"], region["dry_season"]
    year = latest_season(region, date.today())
    search = Client.open(s2["stac_url"]).search(
        collections=[s2["collection"]], bbox=region["bbox"], max_items=500, query={"eo:cloud_cover": {"lt": 5}},
        datetime=f"{year}-{dry['start_month']:02d}-01/{year}-{dry['end_month']:02d}-28")
    days = defaultdict(list)
    for item in search.items():
        days[item.properties["datetime"][:10]].append(item)
    full = {d: items for d, items in days.items()
            if unary_union([shape(i.geometry) for i in items]).covers(box(*region["bbox"]))}
    if not full:
        sys.exit(f"no day in season {year} has clear scenes over the whole region")
    best = min(full, key=lambda d: max(i.properties["eo:cloud_cover"] for i in full[d]))
    return sorted(full[best], key=lambda i: i.id)


@retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=1, max=20), reraise=True)
def read_picture(href: str, transform: Affine, res: float, w: int, h: int) -> np.ndarray:
    """[3, H, W] of one scene in Web Mercator, from the overview closest to `res` and not from full pixels."""
    with rasterio.Env(**GDAL_ENV):
        with rasterio.open(href) as src:
            sizes = [src.res[0] * f for f in src.overviews(1)]
        level = max((i for i, size in enumerate(sizes) if size <= res * 1.1), default=0)
        with rasterio.open(href, overview_level=level) as src, WarpedVRT(
                src, crs="EPSG:3857", transform=transform, width=w, height=h,
                resampling=Resampling.average if src.res[0] < res * 0.6 else Resampling.cubic) as vrt:
            return vrt.read()


def read_mosaic(scenes: list, z: int, xs: range, ys: range) -> np.ndarray:
    """[H, W, 3] picture of a block of tiles; zero where no scene reaches."""
    left, top, res = tile_origin(xs[0], ys[0], z)
    h, w = len(ys) * 256, len(xs) * 256
    out = np.zeros((3, h, w), "uint8")
    for item in scenes:
        part = read_picture(item.assets["visual"].href, from_origin(left, top, res, res), res, w, h)
        out = np.where((out == 0).all(axis=0), part, out)
    return out.transpose(1, 2, 0)


def build_basemap(region: dict, folder: Path) -> dict:
    out = folder / "basemap"
    shutil.rmtree(out, ignore_errors=True)
    scenes, count, size = mosaic_scenes(region), 0, 0
    print("basemap scenes:", ", ".join(i.id for i in scenes), flush=True)
    for z in BASEMAP_ZOOMS:
        xs, ys = tile_range(region["bbox"], z)
        img = read_mosaic(scenes, z, xs, ys)
        empty = (img == 0).all(axis=2)
        print(f"  zoom {z}: {len(xs) * len(ys)} tiles, {empty.mean():.1%} outside the scenes", flush=True)
        img = (255 * (img / 255.0) ** BASEMAP_GAMMA).round().astype("uint8")
        img[empty] = BASEMAP_EMPTY
        for x in xs:
            for y in ys:
                r, c = (y - ys[0]) * 256, (x - xs[0]) * 256
                path = out / str(z) / str(x) / f"{y}.jpg"
                path.parent.mkdir(parents=True, exist_ok=True)
                Image.fromarray(img[r:r + 256, c:c + 256]).save(path, quality=78, optimize=True)
                count, size = count + 1, size + path.stat().st_size
    day = scenes[0].properties["datetime"][:10]
    return {"tiles": "basemap/{z}/{x}/{y}.jpg", "minzoom": BASEMAP_ZOOMS[0], "maxzoom": BASEMAP_ZOOMS[-1],
            "count": count, "bytes": size, "date": day, "gamma": BASEMAP_GAMMA,
            "scene_ids": [i.id for i in scenes],
            "attribution": f"Basemap: contains modified Copernicus Sentinel data ({day[:4]})"}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--region", required=True)
    p.add_argument("--refresh", action="store_true", help="accept changed source data and rebuild everything")
    args = p.parse_args()
    folder = Path("regions") / args.region
    region = yaml.safe_load((folder / "region.yaml").read_text(encoding="utf-8"))
    path = folder / "rasters" / "MANIFEST.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    known = {r["id"]: r for r in old.get("rasters", [])}

    manifest = {"region": region["id"], "bbox": region["bbox"], "rasters": old.get("rasters", []),
                "overlays": old.get("overlays", []), "basemap": old.get("basemap")}

    def save(**done) -> None:           # after every part, so a failure later on does not lose what is finished
        manifest.update(done)
        parts = [*manifest["rasters"], *([manifest["basemap"]] if manifest["basemap"] else [])]
        manifest["attribution"] = [p["attribution"] for p in parts]
        path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    specs = layer_specs(region)
    for spec in specs:
        known[spec["id"]] = build_raster(spec, region, folder, known.get(spec["id"]), args.refresh)
        save(rasters=[known[s["id"]] for s in specs if s["id"] in known])
    drawn = {o["id"]: o for o in manifest["overlays"] if (folder / o["file"]).exists() and not args.refresh}
    save(overlays=[drawn.get(s["id"]) or build_overlay(s, region, folder) for s in specs])
    if args.refresh or not manifest["basemap"] or not (folder / "basemap").exists():
        save(basemap=build_basemap(region, folder))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
