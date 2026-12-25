# Credits

Fill this in as dependencies are added. The hackathon rules require every third-party component to be credited here and on Devpost.

## Data

| Dataset | Provider | Licence or terms | Used for |
|---|---|---|---|
| Sentinel-2 Level-2A | European Union, Copernicus / ESA | Copernicus open data terms. Attribution: "Contains modified Copernicus Sentinel data [year]" | Seasonal canopy series and image chips |
| Sentinel-2 COG archive and Earth Search STAC API | Element 84, AWS Open Data | See provider terms | Access to Sentinel-2 |
| Global Forest Cover 2020, Version {{n}} | European Commission, Joint Research Centre | See dataset page | Screening: forest at the cutoff |
| Global Forest Change v{{n}} | Hansen / UMD / Google / USGS / NASA | CC BY 4.0 | Screening: tree-cover loss |
| WorldCover 2020 v100 | ESA WorldCover consortium | CC BY 4.0 | Screening fallback; context |
| OpenStreetMap (if used) | OpenStreetMap contributors | ODbL | Candidate plot polygons, names removed |
| Basemap tiles | {{provider}} | {{terms}} | Map background |

Confirm each licence on the provider's page before publishing; the entries above are starting points.

## Models

| Model | Provider | Used for |
|---|---|---|
| {{id}} | {{provider}} | {{agents}} |

## Libraries

Generate with `pip-licenses` and `npx license-checker`, and paste the tables here.

## Tools

An AI coding assistant ({{name}}) was used to plan and write code. A planning package produced with AI assistance on 25 December 2026 supplied the specifications and a tested reference core.

## Images

{{any photograph, with author and licence}}
