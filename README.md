# Disaster Healthcare Simulator

An experimental Los Angeles County MVP for comparing disaster exposure and geographic access to emergency care. The Palisades prototype applies three reported January 8, 2025 road restrictions to a contemporary OpenStreetMap network and compares modeled ED routes for 2020 Census blocks. The dashboard also includes a 2020–2024 ACS tract layer, HCAI 2025 hospital data, and historical earthquake exposure from USGS ShakeMap MMI grids. These are planning estimates, not measured disaster traffic, patient demand, or live hospital capacity.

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

### Palisades road accessibility

The default dashboard view displays precomputed paired routes, an adjustable additional-delay threshold, newly disconnected blocks, estimated adults with asthma, and source/mapping notes. The three reported restrictions are a subset; the contemporary road graph does not reconstruct actual January 2025 journeys.

The API serves `GET /api/simulations/accessibility/palisades-20250108` from the included result artifact. To regenerate after downloading the documented source files, run `python -m app.palisades_ingestion` from `backend/`. See [docs/palisades-accessibility.md](docs/palisades-accessibility.md) for measured results, exact inputs, methods, exclusions, and reproduction instructions. This does not implement a wildfire spread model.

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
