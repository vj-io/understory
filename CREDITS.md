# Credits

Every third-party dataset, model, library, font and tool used by Understory, with the attribution its licence asks for.

The terms of the data sets were read at the pages named below on 25 December 2026.

## Synthetic content

The growers, the land records and the photographs of this project are synthetic. Every generated land record carries the watermark `SYNTHETIC SAMPLE — NOT A GOVERNMENT RECORD`. No real emblem, seal or signature is reproduced. Grower names come from the generator, not from any real register. Nothing here describes a real farm or a real holder.

## Data

| Dataset | Version used | Provider | Licence or terms, and where they were read | Attribution | Used for |
|---|---|---|---|---|---|
| Sentinel-2 Level-2A | 2019 to 2026 | European Union, Copernicus programme | Free access, reproduction, distribution and adaptation with a notice ([legal notice](https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice)) | Contains modified Copernicus Sentinel data 2019 to 2026 | Seasonal canopy series and image chips |
| Sentinel-2 cloud-optimised scenes | As above | [AWS Open Data](https://registry.opendata.aws/sentinel-2-l2a-cogs/) | As above | As above | Scene access |
| Earth Search STAC API | Current catalogue | Element 84 | "A free-to-use STAC API" without guaranteed service ([page](https://element84.com/earth-search/)); no licence text is published | Earth Search by Element 84 | Scene search |
| Global Forest Cover 2020 | Version 3 | European Commission, Joint Research Centre; tiles from Global Forest Watch | May be used by anyone without permission, licence or royalty; citation requested ([catalogue page](https://developers.google.com/earth-engine/datasets/catalog/JRC_GFC2020_V3)). The JRC's own page was not reachable. | Bourgoin, Verhegghen and others (2024), Global map of forest cover 2020, version 3. European Commission, Joint Research Centre | Screening: forest at the cutoff |
| Global Forest Change | Version 1.13, loss year | Hansen, Potapov, Moore, Hancher and others, University of Maryland | CC BY 4.0 ([download page](https://storage.googleapis.com/earthenginepartners-hansen/GFC-2025-v1.13/download.html)) | Source: Hansen/UMD/Google/USGS/NASA | Screening and evaluation: tree-cover loss |
| ESA WorldCover 2020 | Version 100 | ESA WorldCover consortium | CC BY 4.0 ([data access](https://esa-worldcover.org/en/data-access)) | © ESA WorldCover project 2020 / Contains modified Copernicus Sentinel data (2020) processed by ESA WorldCover consortium | Screening: tree cover |
| OpenStreetMap orchards | Extract of 22 December 2026 | OpenStreetMap contributors | Open Database License ([copyright page](https://www.openstreetmap.org/copyright)) | © OpenStreetMap contributors | Plot boundaries of the demo; names removed |

The three files in `regions/kodagu/rasters/` are clips of the JRC, UMD and ESA maps to the box in `region.yaml`; the JRC file is put together from map tiles. `MANIFEST.json` beside them records the source, date and hash of each. The files in `data/candidates/`, `evaluation/e7_sites.geojson` and the plot boundaries that the demo generator derives from them contain OpenStreetMap data and are under the Open Database License.

## Models

| Model | Provider | Used for | Terms |
|---|---|---|---|
| `claude-sonnet-5-6` (`MODEL_REASONING`) | Anthropic | Adjudicator, challenger, archivist | Anthropic terms of the account that is used |
| `claude-haiku-5-5` (`MODEL_FAST`) | Anthropic | Intake, surveyor, scout, liaison | Anthropic terms of the account that is used |

The recorded run and the model-backed evaluation suites reached these models through Claude Code in headless mode (`scripts/claude_cli_gateway.py`).

## Fonts

| Font | Licence | Used for |
|---|---|---|
| Noto Sans, Noto Sans Kannada, Malayalam and Tamil | SIL Open Font License 1.1, texts in `data/fonts/` | Generated land records |
| Hind Mysuru, Fira Mono, Noto Sans Malayalam and Tamil | SIL Open Font License 1.1, through the `@fontsource` packages | Web client |

## The film

The [film](https://vj-io.github.io/understory/film/) is a web page drawn frame by frame. Every figure in it is read from the recording or from `evaluation/results/`. The kill scene replays the published failure run at a higher speed. The application windows are captures of the two deployed sites.

| Item | Source | Licence or terms |
|---|---|---|
| Satellite scenes | Contains modified Copernicus Sentinel data 2019 to 2026 | As above |
| Globe | NASA Blue Marble, NASA Earth Observatory | Free to use with credit to NASA |
| Narration | Generated voice, Kokoro-82M | Apache-2.0 |
| Music and sounds | Made in code for this film | None needed |
| Look | "Satellite briefing" style of Lemo-Opuscar, by Lemomo | Code MIT; style notes CC BY-NC 4.0 with a permission for own films |
| Barlow Condensed, IBM Plex Mono, Hind Mysuru | Google Fonts, Fontsource | SIL Open Font License 1.1 |

## Libraries

Python packages declared in `pyproject.toml`. Versions and licences are those installed in the project environment on 25 December 2026, read with `importlib.metadata`. Only direct dependencies are listed.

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

Direct packages in `web/package.json`, read from the installed packages on 25 December 2026.

| Package | Version | Licence | Kind |
|---|---|---|---|
| @fontsource/fira-mono | 5.3.1 | OFL-1.1 | runtime |
| @fontsource/hind-mysuru | 5.3.1 | OFL-1.1 | runtime |
| @fontsource/noto-sans-malayalam | 5.3.1 | OFL-1.1 | runtime |
| @fontsource/noto-sans-tamil | 5.3.1 | OFL-1.1 | runtime |
| maplibre-gl | 6.23.1 | BSD-3-Clause | runtime |
| react | 19.3.1 | MIT | runtime |
| react-dom | 19.3.1 | MIT | runtime |
| @eslint/js | 10.0.1 | MIT | dev |
| @playwright/test | 1.64.1 | Apache-2.0 | dev |
| @tailwindcss/vite | 4.3.5 | MIT | dev |
| @types/geojson | 7946.0.16 | MIT | dev |
| @types/node | 22.20.8 | MIT | dev |
| @types/react | 19.3.4 | MIT | dev |
| @types/react-dom | 19.3.0 | MIT | dev |
| @vitejs/plugin-react | 6.4.0 | MIT | dev |
| ajv | 8.20.0 | MIT | dev |
| ajv-formats | 3.0.1 | MIT | dev |
| eslint | 10.17.0 | MIT | dev |
| eslint-plugin-react-hooks | 7.1.1 | MIT | dev |
| tailwindcss | 4.3.5 | MIT | dev |
| typescript | 6.0.3 | Apache-2.0 | dev |
| typescript-eslint | 8.77.0 | MIT | dev |
| vite | 8.4.6 | MIT | dev |
| vitest | 5.1.2 | MIT | dev |
| yaml | 2.9.1 | ISC | dev |

## Tools

- Claude Code, an AI coding assistant, was used to plan and write the code.
- A planning package produced with AI assistance on 25 December 2026 supplied the specifications, the evaluation plan and a tested reference core. The parts it supplied are `policy/adjudication.v1.yaml`, `src/understory/workflow/states.py`, `src/understory/policy/engine.py`, `src/understory/geo/`, `src/understory/eo/change.py`, `src/understory/dossier/claims.py` and `docs/`.

## Images

No stock photographs are used. The pictures in `docs/images/` are screenshots of this project; the satellite pictures in them contain modified Copernicus Sentinel data.
