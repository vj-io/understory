# Credits

Every third-party dataset, model, library, font and tool used by Understory, with the attribution its licence asks for.

"Checked" means the licence terms were read on the provider's page on 25 December 2026. "Not checked" means they were not; the entry names the source that was relied on instead. Confirm the rest before publishing.

## Synthetic content

The growers, the land records and the photographs of this project are synthetic. Every generated land record carries the watermark `SYNTHETIC SAMPLE — NOT A GOVERNMENT RECORD`. No real emblem, seal or signature is reproduced. Grower names come from the generator, not from any real register. Nothing here describes a real farm or a real holder.

## Data

| Dataset | Version used | Provider | Licence or terms | Attribution | Used for |
|---|---|---|---|---|---|
| Sentinel-2 Level-2A | L2A, 2019 to 2026 | European Union, Copernicus programme (operated by ESA) | Copernicus open data terms. Access is free, full and open per the AWS Open Data registry entry (checked). The Copernicus policy page was reached; its wording was not confirmed. | "Contains modified Copernicus Sentinel data [year]" | Seasonal canopy series and image chips |
| Sentinel-2 COG archive | Cloud-optimised GeoTIFFs | AWS Open Data (registry entry) | As for Sentinel-2 above | As above | Scene access |
| Earth Search STAC API | Current catalogue | Element 84 | Not checked. The GitHub licence file could not be fetched. | Not checked | Scene search |
| Global Forest Cover 2020 | V3 (`jrc_gfc2020_v3` in `regions/kodagu/region.yaml`) | European Commission, Joint Research Centre; served by Global Forest Watch | Not checked. The JRC access page was reached but no licence text was found in it. | Not checked | Screening: forest at the cutoff |
| Global Forest Change | v1.13, loss through 2025 (`umd_gfc_v1_13_lossyear`) | Hansen, Potapov et al. (UMD); Google; USGS; NASA | CC BY 4.0, as stated in the planning package. The Earth Engine catalogue page was reached but its licence text was not found there. | "Hansen/UMD/Google/USGS/NASA Tree Cover Loss and Gain Data" (confirm the exact wording on the dataset page) | Screening: tree-cover loss |
| ESA WorldCover 2020 | v100 | ESA WorldCover consortium | CC BY 4.0, as stated in the planning package. Not checked at source (the site did not answer). | "ESA WorldCover project 2020 produced by Terrascope; contains modified Copernicus Sentinel data [2020]" (confirm) | Screening fallback; land-cover context |
| OpenStreetMap orchard extract | Snapshot 2026-12-22 (`data/candidates/osm_orchards_kodagu.geojson`) | OpenStreetMap contributors | ODbL 1.0, as stated in the file's own attribution field. The copyright page was not read (HTTP error). | "© OpenStreetMap contributors, ODbL 1.0" | Candidate plot polygons; names removed |

## Models

| Model | Provider | Used for | Terms |
|---|---|---|---|
| `claude-sonnet-5-6` (`MODEL_REASONING`) | Anthropic | Adjudicator, challenger, archivist | Anthropic commercial terms. Not checked. |
| `claude-haiku-5-5` (`MODEL_FAST`) | Anthropic | Intake, surveyor, scout, liaison | Anthropic commercial terms. Not checked. |

Model IDs come from `.env.example`. Confirm them against the provider's current model list before a live run.

## Fonts

| Font | Licence | Status |
|---|---|---|
| Noto Sans (all families) | SIL Open Font License 1.1 | Named in the brief. Nothing in this repository bundles or references Noto. The web page uses the system UI font stack. Remove this row unless a rendered dossier later uses Noto. |

## Libraries

Python packages declared in `pyproject.toml`. Versions and licences are those installed in the project environment on 25 December 2026, read with `importlib.metadata`. Only direct dependencies are listed; regenerate the full tree with `pip-licenses` before publishing.

| Package | Version | Licence (as declared in package metadata) | Kind |
|---|---|---|---|
| fastapi | 0.168.4 | MIT | runtime |
| uvicorn | 0.58.0 | BSD-3-Clause | runtime |
| pydantic | 2.14.4 | MIT | runtime |
| pydantic-settings | 2.16.4 | MIT | runtime |
| sqlalchemy | 2.1.10 | MIT | runtime |
| psycopg | 3.3.11 | LGPL-3.0-only | runtime |
| httpx | 0.29.0 | BSD-3-Clause | runtime |
| tenacity | 9.2.1 | Apache-2.0 | runtime |
| pyyaml | 6.0.5 | MIT | runtime |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | runtime |
| shapely | 2.2.0 | BSD-3-Clause | runtime |
| pyproj | 3.8.0 | MIT | runtime |
| rasterio | 1.5.2 | BSD-3-Clause | runtime |
| pystac-client | 0.9.1 | Apache-2.0 | runtime |
| pillow | 13.0.0 | MIT-CMU | runtime |
| anthropic | 2.25.0 | Apache-2.0 | runtime |
| sse-starlette | 4.0.1 | BSD-3-Clause | runtime |
| python-multipart | 0.0.37 | Apache-2.0 | runtime |
| pytest | 9.2.0 | MIT | dev |
| pytest-asyncio | 1.5.0 | Apache-2.0 | dev |
| ruff | 0.17.8 | MIT | dev |
| respx | 0.23.1 | BSD-3-Clause | dev |
| adaption | not installed | not checked | optional extra, only for `scripts/adaption_dataset.py` |

<!-- BEGIN web packages: filled by the coordinator (npx license-checker) -->
_Not yet generated._
<!-- END web packages -->

## Tools

- Claude Code, an AI coding assistant, was used to plan and write the code.
- A planning package produced with AI assistance on 25 December 2026 supplied the specifications, the evaluation plan and a tested reference core. The parts it supplied are `policy/adjudication.v1.yaml`, `src/understory/workflow/states.py`, `src/understory/policy/engine.py`, `src/understory/geo/`, `src/understory/eo/change.py`, `src/understory/dossier/claims.py` and `docs/`.

## Images

No photographs are included. Any image added later goes in this section with its author and licence.
