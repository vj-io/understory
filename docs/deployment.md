# Deployment

## What is running

| Part | Where | What it does |
|---|---|---|
| Recording | GitHub Pages, <https://vj-io.github.io/understory/> | The client with a recorded run as plain files. No server, so it is always up |
| Live desk | Render, <https://understory-desk.onrender.com> | The whole service in one container. Try your own plots here |
| Database | Neon, PostgreSQL | State, events and queue of the live desk |

The live desk runs on free plans. It sleeps when nobody uses it, so the first page can take about a minute. It has
512 MB of memory and works on one plot at a time: "Run live on five plots" took four and a half minutes on
25 December 2026. It has no model key, so new plots run on rules alone: no records are read and no narrative is
written. The two recorded cohorts on it were made with the agents switched on.

## The live desk

One image, built from the `Dockerfile`, with the worker inside the web process. Settings that differ from
`.env.example`:

| Setting | Value | Why |
|---|---|---|
| `EMBEDDED_WORKER` | `1` | One container for web and worker |
| `WORKER_CONCURRENCY`, `STAC_MAX_CONCURRENCY` | `1`, `2` | With the defaults a 512 MB container ran out of memory while reading imagery |
| `IMAGERY_MEMORY_MB`, `GDAL_CACHEMAX`, `MALLOC_ARENA_MAX` | `32`, `32`, `2` | The same |
| `MAX_UPLOAD_MB`, `MAX_STORED_MB` | `4`, `200` | The same, and the free database's size |
| `CLIENT_IP_HEADER` | `CF-Connecting-IP` | Two proxies stand in front, so the last `X-Forwarded-For` entry is not the visitor. The outer proxy refuses a request that brings this header itself |
| `DATABASE_URL` | secret | |

The schema is applied once: `psql "$DATABASE_URL" -f src/understory/db/schema.sql`.

To switch the agents on, set `ANTHROPIC_API_KEY` on the service. Nothing else changes.

For real growers set `DEMO_MODE=false` and a `REVIEWER_TOKEN`, run the worker as its own process
(`python -m understory.worker`) and do not use a free plan.

## How the recording was made

```
python scripts/claude_cli_gateway.py --port 8099        # only on a machine without a model key
```

The service ran on a development machine with these settings, on an empty database:

```
ANTHROPIC_BASE_URL=http://127.0.0.1:8099 ANTHROPIC_API_KEY=local LLM_TIMEOUT_S=180 LLM_MAX_CONCURRENCY=6
MODEL_FAST=claude-haiku-5-5 MODEL_REASONING=claude-sonnet-5-6
WORKER_CONCURRENCY=6 EMBEDDED_WORKER=1 DEMO_MODE=true
MAX_PLOTS_PER_UPLOAD=60 LIVE_RUN_PER_IP_CAP=500 LIVE_RUN_DAILY_CAP=500 VISITOR_DATA_HOURS=2000
```

1. `make demo` wrote the growers, their land records and their replies.
2. Two uploads, one right after the other: `growers_tree_cover.csv` with the tree-cover profile and the land records on hand of KG-004,
   KG-016 and KG-036; `growers.csv` with the EU map profile and those of KG-001 and KG-002.
3. `scripts/play_growers.py` answered the desk's messages as the growers would. It reads only what the desk sent.
4. A script signed six reviewer decisions, under the name "Scripted reviewer (demo)".
5. `scripts/record_replay.py --cohort <id> --export <folder> --api <address>` checked every audit chain, marked the
   cohort as recorded and wrote the static copy.

The live desk's database was loaded from the recording's, without its job queue.

## The static copy

```
cd web && VITE_SNAPSHOT_BASE=./snapshot VITE_LIVE_DESK=https://vj-io.github.io/understory/desk/ npm run build
```

`web/dist-snapshot/` with the exported folder beside it as `snapshot/` is the whole site. It is published from the
`gh-pages` branch. The same branch holds the film (`film/`) and a page that wakes the live desk and opens it
(`desk/`): the free server sleeps after 15 minutes, and may answer 502 while it starts.
