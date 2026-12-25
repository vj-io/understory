#!/usr/bin/env python
"""Mark a finished cohort as the demo recording, and optionally export what the client needs to show it.

    python scripts/record_replay.py --cohort <id>
    python scripts/record_replay.py --cohort <id> --export web/dist/snapshot --api http://localhost:8080

Recording needs the database (DATABASE_URL); export reads a running API and writes static files: `/api/x/y?q`
becomes `<dir>/x/y.json`; blobs keep the name the client asks for, so the host must send them as `image/*`.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

import httpx
from sqlalchemy import text

from understory.config import settings
from understory.db import store
from understory.workflow import states as st

_ID = re.compile(r"^[A-Za-z0-9_-]+$")                     # ids become file names
_BLOB_URL = re.compile(r"blobs/([0-9a-f]{64})")


class Refused(RuntimeError):
    pass


def record(cohort_id: str):
    """Set cohorts.recorded_at if the run is over and its audit trail holds. Returns the recording date."""
    with store.tx() as c:
        cohort = store.cohort(c, cohort_id)
        if cohort is None:
            raise Refused("no such cohort")
        if cohort["recorded_at"]:
            return cohort["recorded_at"]
        c.execute(text("SELECT 1 FROM plots WHERE cohort_id = :c FOR UPDATE"), {"c": cohort_id})
        plots = store.cohort_plots(c, cohort_id)
        problems = [] if plots else ["the cohort has no plots"]
        problems += [f"{p['id']} is still in {p['state']}" for p in plots if p["state"] not in st.PARKED | st.TERMINAL]
        # The reply-deadline timer of a waiting plot is queued for days ahead: that alone is not work in progress.
        jobs = c.execute(text("""SELECT j.step, j.plot_id FROM jobs j JOIN plots p ON p.id = j.plot_id
                                 WHERE p.cohort_id = :c AND j.status IN ('queued', 'running')
                                 AND NOT (j.step = 'timeout' AND j.status = 'queued' AND j.run_after > now())"""),
                         {"c": cohort_id}).all()
        problems += [f"live {step} job for {plot}" for step, plot in jobs]
        problems += [f"{p['id']}: the event chain does not verify" for p in plots
                     if not store.verify_chain(store.plot_events(c, p["id"]))]
        if problems:
            more = f" (and {len(problems) - 10} more)" if len(problems) > 10 else ""
            raise Refused("; ".join(problems[:10]) + more)
        # Left queued, a reply deadline would fire days later and change the plot and its events under the replay.
        c.execute(text("""UPDATE jobs SET status = 'done', last_error = 'cancelled: cohort recorded'
                          WHERE status = 'queued' AND plot_id IN (SELECT id FROM plots WHERE cohort_id = :c)"""),
                  {"c": cohort_id})
        # In demo mode the public list holds only cohorts marked as demo.
        return c.execute(text("UPDATE cohorts SET recorded_at = now(), is_demo = true WHERE id = :c "
                              "RETURNING recorded_at"), {"c": cohort_id}).scalar_one()


def export(client: httpx.Client, cohort_id: str, out: Path) -> int:
    """Write the responses for one recorded cohort. Returns the number of files."""
    written: list[Path] = []

    def save(path: str, data: bytes) -> None:
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written.append(target)

    def get(path: str, *, optional: bool = False, **params) -> httpx.Response | None:
        r = client.get(f"/api/{path}", params=params)
        if optional and r.status_code in (404, 409):       # nothing packaged yet, or no dossier for this plot
            return None
        r.raise_for_status()
        return r

    def dump(path: str, value) -> None:
        save(f"{path}.json", json.dumps(value, ensure_ascii=False).encode())

    def safe(value: str) -> str:
        if not _ID.match(value):
            raise Refused(f"unexpected id from the API: {value!r}")
        return value

    base = f"cohorts/{safe(cohort_id)}"
    summary = get(base).json()
    if not summary.get("recorded_at"):
        raise Refused("the API does not report this cohort as recorded: check it uses the same database")
    dump(base, summary)
    # Only what was exported here, now or by an earlier call: the other cohorts may be visitors'.
    dump("cohorts", [c for c in get("cohorts").json() if (out / "cohorts" / f"{safe(c['id'])}.json").exists()])
    for name in ("healthz", "policy", "metrics"):
        dump(name, get(name).json())
    region_id = safe(summary["region"])
    region = get(f"regions/{region_id}").json()
    dump(f"regions/{region_id}", region)
    for overlay in region["overlays"]:
        path = f"regions/{region_id}/overlays/{safe(overlay['id'])}.png"
        if r := get(path, optional=True):
            save(path, r.content)
    # The tiles are asked for by number, so they come from the region pack that the API serves them from.
    tiles = settings().regions_dir / region_id / "basemap"
    if tiles.is_dir():
        shutil.copytree(tiles, out / f"regions/{region_id}/basemap", dirs_exist_ok=True)

    events, after = [], None
    while True:                                            # the query is dropped, so all pages become one file
        page = get(f"{base}/events", limit=5000, **({"after": after} if after else {})).json()
        events += page["events"]
        after = page["next"]
        if not after or not page["events"]:
            break
    dump(f"{base}/events", {"events": events, "next": None})
    if r := get(f"{base}/export.geojson", optional=True):
        dump(f"{base}/export.geojson", r.json())

    cards = get(f"{base}/plots").json()
    dump(f"{base}/plots", cards)
    blobs: set[str] = set()
    for feature in cards["features"]:
        plot = f"plots/{safe(feature['properties']['id'])}"
        detail = get(plot).json()
        dump(plot, detail)
        dump(f"{plot}/chain", get(f"{plot}/chain").json())
        if r := get(f"{plot}/dossier", optional=True, format="html"):
            save(f"{plot}/dossier.html", r.content)
        blobs |= set(_BLOB_URL.findall(json.dumps(detail)))
        blobs |= {d["blob_id"] for d in (detail.get("decision") or {}).get("documents", [])}
    for blob in sorted(blobs):
        save(f"blobs/{safe(blob)}", get(f"blobs/{blob}").content)
    return len(written)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cohort", required=True)
    ap.add_argument("--export", type=Path, help="directory for the static copy")
    ap.add_argument("--api", default="http://localhost:8080")
    args = ap.parse_args(argv)
    try:
        print(f"recorded {record(args.cohort):%Y-%m-%d}")
        if args.export:
            with httpx.Client(base_url=args.api, timeout=60) as client:
                print(f"wrote {export(client, args.cohort, args.export)} files to {args.export}")
    except Refused as exc:
        raise SystemExit(f"refused: {exc}") from None


if __name__ == "__main__":
    main()
