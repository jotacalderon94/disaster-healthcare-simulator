# Disaster Healthcare Simulator

The product guides healthcare planners through a preparedness workflow: explore population and hospitals, examine earthquake exposure, estimate additional demand, configure hospital resources, and run a network preparedness analysis. Accessibility is a complementary geographic vulnerability analysis. The Palisades accessibility model is not mathematically coupled to demand or capacity.

An experimental Los Angeles County MVP for exploring disaster exposure, estimated medical demand, hospital capacity, and geographic access to care. The county dashboard includes 2020–2024 ACS tract population estimates, HCAI Final 2025 hospital data, CMS staffing investigation data, and precomputed USGS ShakeMap exposure. The Palisades scenario compares modeled ED routes for 2020 Census blocks under three reported January 8, 2025 road restrictions applied to a contemporary OpenStreetMap network. Population and access values are estimates; hospital utilization indicators are historical proxies. These analyses do not measure disaster traffic, patient demand, injury, damage, or live hospital capacity, and do not predict patient choices or allocate patients.

## Requirements

- Python 3.12 and the existing backend dependencies in `backend/requirements.txt`
- Node.js and npm

## Run locally (PowerShell)

Open two PowerShell terminals from the repository root.

### Backend

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload
```

If your virtual environment is located at the repository root instead, activate it with `.\.venv\Scripts\Activate.ps1` before changing directories. The API is available at `http://localhost:8000`; its health check is `http://localhost:8000/api/health` and interactive API docs are at `http://localhost:8000/docs`.

The backend accepts a comma-separated `FRONTEND_ORIGINS` environment variable. By default, CORS allows `http://localhost:3000` and `http://127.0.0.1:3000`.

### Refresh the population dataset

The population data ingestion is a manual operation; the API and frontend read the processed files and never contact the Census API. From the repository root:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.data_ingestion
```

The script reads `backend/.env` (or `CENSUS_API_KEY` from the process environment), makes two Census API requests for tract and county estimates, validates the join, and writes GeoJSON plus a metadata JSON file under `data/processed/`. Keep `backend/.env` private; do not copy its key into frontend environment variables.

The API exposes `GET /api/population/tracts` and `GET /api/population/summary`. For details on sources, transformations, and limits, see [docs/population-data.md](docs/population-data.md).

### Refresh the hospital dataset

The hospital pipeline reads the local HCAI workbook and never calls an external API. From the repository root:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.hospital_ingestion
```

It writes `data/processed/la_county_hospitals_2025.geojson` and `data/processed/la_county_hospitals_2025_metadata.json`. The API exposes `GET /api/hospitals` and `GET /api/hospitals/summary`. Keep the original `data/raw/hosp25_util_data_final.xlsx` unchanged. Filtering, field mappings, duplicate resolution, formulas, limitations, and a developer walkthrough are documented in [docs/hospital-data.md](docs/hospital-data.md).

### Refresh historical earthquake exposure

The earthquake pipeline reads the local USGS catalog and the three ShakeMap directories, then precomputes exposure using the processed population and hospital layers. It makes no network requests:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m app.earthquake_ingestion
```

The pipeline writes `data/processed/earthquake_scenarios.json` and one result under `data/processed/earthquake_exposure/` per supported event. The API exposes `GET /api/disasters/earthquakes` and `POST /api/simulations/exposure`; the latter accepts a `disaster_type` and `event_id`. Wildfire scenarios are not implemented. Review [docs/earthquake-data.md](docs/earthquake-data.md) for source validation and [docs/exposure-model.md](docs/exposure-model.md) for grid reconstruction, formulas, performance, results, and the developer walkthrough.

### Estimate medical demand

`POST /api/simulations/medical-demand` accepts a custom stress test or caller-supplied historical reference and returns deterministic expected patient counts by tract, severity, and arrival interval. Population-weighted custom demand does not require an earthquake. Earthquake-exposure-weighted demand reuses stored tract exposure and reports incomplete ShakeMap coverage. The model does not assign hospitals or estimate capacity. Parameters are illustrative and unvalidated; see [docs/medical-demand-model.md](docs/medical-demand-model.md) for the contract, assumptions, and limitations.

### Estimate hospital capacity

`POST /api/simulations/hospital-capacity` returns versioned per-hospital and network estimates using HCAI's 2025 licensed beds and historical utilization. It supports the same 48-hour P0.1 arrival buckets, illustrative ED treatment/acute LOS/critical LOS parameters, network-wide and facility-level reductions, closures, and surge additions. Basic and Comprehensive ED levels are eligible under the conservative MVP policy; Standby and unreported levels remain unverified. Missing or inconsistent source values remain unknown. This endpoint does not allocate patients, infer damage from MMI, or use CMS affiliations as staffing. Example request:

```json
{
  "ed_treatment_duration_hours": 4,
  "acute_inpatient_los_hours": 72,
  "critical_inpatient_los_hours": 120,
  "network_intervention": {
    "non_icu_gac_capacity_reduction_percent": 10,
    "icu_capacity_reduction_percent": 0,
    "ed_station_capacity_reduction_percent": 15,
    "additional_non_icu_gac_beds": 0,
    "additional_icu_beds": 0,
    "additional_ed_treatment_stations": 0
  },
  "hospital_interventions": {
    "106190243": {"additional_icu_beds": 4}
  }
}
```

The response includes `schema_version`, a deterministic `scenario_id`, `parameters_used`, `hospital_capacity` keyed by HCAI `facility_id`, and `network_totals` with known-value coverage. See [docs/hospital-capacity-model.md](docs/hospital-capacity-model.md) for formulas, precedence, response details, and limitations.

### Network preparedness analysis (P0.7)

`POST /api/simulations/network-assessment` reuses one medical-demand configuration and the existing hospital-capacity intervention model to compare baseline, disrupted, and mitigated resources. ED treatment requirements are matched to arrival buckets and estimated ED treatment slots. Acute and critical arrivals contribute concurrent non-ICU and ICU bed requirements using uniform within-bucket arrivals and fixed LOS assumptions. Demand can be explicitly imported from the last successful custom Demand run; Capacity can be imported as disruption and mitigation settings, including hospital-specific overrides. Imported inputs are shown and Assessment must be run again. Historical-reference Demand configurations are not partially imported. Results identify the primary modeled constraint, critical interval, shortfall change, and aggregate/per-hospital resource estimates. They are not patient allocation, queues, denied care, outcomes, or proof of geographic access. See [docs/network-assessment-model.md](docs/network-assessment-model.md) for equations, verification approach, sources, coverage, and limits.

### Preprocess healthcare accessibility (P0.3A)

The offline pipeline uses OSMnx 2.2.0 and NetworkX 3.7 to build a cached directed OpenStreetMap driving graph and estimate tract-to-hospital free-flow travel times. From `backend/`, run `python -m app.accessibility_ingestion --download` when Overpass access is available. The raw graph is retained under ignored `data/raw/osm/`; the versioned matrix is written under `data/processed/`. The matrix is not served by the runtime API or frontend. Countywide OSM ingestion is suspended while the integrated Palisades scenario uses its included precomputed artifact. The prior small OSMnx feasibility request was blocked by outbound network permissions; details and assumptions are in [docs/road-network-accessibility.md](docs/road-network-accessibility.md).

### Palisades road accessibility

The sixth dashboard tab displays the included precomputed paired routes, an adjustable additional-delay threshold, newly unreachable blocks, baseline-unreachable blocks, snap-excluded blocks, estimated adults with asthma, and source/mapping notes. The three reported restrictions are a subset; the contemporary road graph does not reconstruct actual January 2025 journeys. This is a modeled historical counterfactual, not observed healthcare deprivation.

The API serves `GET /api/simulations/accessibility/palisades-20250108` from the included `data/processed/palisades_accessibility.json`; normal application use needs no raw-data download or regeneration. Regeneration requires the documented raw Overpass response, Census 2020 PL94-171 ZIP, CDC PLACES extract and metadata, CAL FIRE report snapshot, and existing processed HCAI hospital layer. The Palisades route set includes Basic, Standby, and Comprehensive ED classifications. P0.2 capacity uses a more conservative Basic-and-Comprehensive policy; destination sets differ and must not be compared directly. See [docs/palisades-accessibility.md](docs/palisades-accessibility.md) and [data/DATASETS.md](data/DATASETS.md) for provenance, methods, exclusions, and reproduction instructions. This does not implement wildfire spread.

### Frontend

```powershell
cd frontend
Copy-Item .env.example .env.local
npm ci
npx next typegen
npm run dev
```

Open `http://localhost:3000`. Set `NEXT_PUBLIC_API_URL` in `frontend/.env.local` if the API is running at a different address. Restart the frontend after changing environment variables.

The interactive base map uses OpenStreetMap tiles and requires an internet connection in the browser. No external map API key is required.

## Project layout

```text
backend/
  app/
    api/                FastAPI routes
    data_ingestion.py   Census API and TIGER population ingestion CLI
    hospital_ingestion.py HCAI workbook filtering and hospital GeoJSON CLI
    hospital_capacity.py Deterministic hospital resource and intervention estimates
    earthquake_ingestion.py USGS grid validation and exposure precompute CLI
    exposure_model.py   Shared indexed spatial exposure engine
    road_accessibility.py Directed road matching and paired ED routing
    palisades_ingestion.py Census/PLACES/road closure ingestion CLI
    simulation.py       Future scenario logic
  main.py               Compatibility entry point
frontend/
  src/app/              Next.js app shell and global styles
  src/components/       Dashboard and client-rendered Leaflet map
data/
  raw/                  Ignored local source datasets
  processed/            Generated population, hospital, exposure, and access artifacts
  scenarios/            Curated closure definitions, source links, and assumptions
```

## Checks

From `backend/`, run `python -m unittest discover -s tests -v` for network-free data and exposure checks. From `frontend/`, run `npm.cmd run lint`, `npm.cmd run typecheck`, and `npm.cmd run build` in PowerShell. The root `.gitignore` excludes local environments, dependencies, build output, secrets, and raw datasets.
