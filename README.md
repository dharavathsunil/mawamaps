# MawaMaps · మావా మ్యాప్స్

**Maps Find Fastest, Mawa Finds Shadiest!**  
Heat-aware shaded routing, relief stops, and multilingual voice/AI safety guidance for gig delivery riders in Hyderabad, built on AWS.

- **Live App:** https://d2lb69nu220cws.cloudfront.net/
- **Author:** Dharavath Sunil

## Repository Structure
- `frontend/` — MapLibre GL web app (`index.html`) with 3-way routing (Fastest, Balanced, Shadiest), live/simulated heat index, waiting-hotspot explorer, relief POI filters, rider crowd-reports, multilingual voice advisor (`EN`, `HI`, `TE`, `MR`), and Ask Mawa AI Shift Coach.
- `lambda/` — Serverless AWS Lambda backend:
  - `hyd-heat-route/` — 3-way shade-weighted routing engine (Fastest, Balanced, Shadiest) over the Hyderabad road network.
  - `hyd-heat-api/` — Core REST API serving live/simulated heat risk, relief stops, rider crowd-reports, and multilingual voice synthesis.
  - `hyd-heat-alert/` — Heat alert threshold evaluation and notification dispatch.
  - `mawamaps-bedrock-advice/` — Amazon Bedrock shift coach (`amazon.nova-lite-v1:0` with multi-model fallback and localized pre-written safety templates), natural-language route parsing, and sanitized contact handling.
  - `mawamaps-subscribe/` — Rider email/SMS alert subscription handler via Amazon SNS.
  - `mawamaps-daily-heat-alert/` — Scheduled daily 6 PM heat forecast alert dispatcher.
- `infra/` — Least-privilege S3 bucket policy restricting CloudFront OAC read access to public web assets (`index.html`, `data/*`, `audio/*`).
- `pipeline/` — Geospatial data-processing pipeline (`Campus_to_cloud.ipynb` / `.py`) for Landsat/Sentinel LST & NDVI composite generation, Pyrosm/OSM relief stop extraction, and waiting-cluster vulnerability scoring across the Hyderabad urban core (`lon 78.25–78.65`, `lat 17.25–17.60`).
- `docs/` — 22-corridor routing validation table (`validation_table.csv`), system architecture diagram, app screenshots, Idea Brief, and Build Summary.
## Documentation
* [Idea Brief](docs/Idea_Brief.pdf) — Problem statement, heat/shade routing approach, measured impact across 22 Hyderabad corridors, and limitations.
* [Build Summary](docs/Build_Summary.pdf) — Data pipeline steps, serverless AWS architecture, design trade-offs, and UI overview.
