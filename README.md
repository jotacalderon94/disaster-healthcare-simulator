# Disaster Healthcare Simulator

An experimental Los Angeles County MVP for exploring how wildfire and earthquake scenarios may affect healthcare demand and hospital capacity. The current version includes a tract-level population layer from the 2020–2024 ACS 5-Year Estimates. It does not include simulation logic or hospital and incident datasets.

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

### Frontend

```powershell
cd frontend
Copy-Item .env.example .env.local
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
    simulation.py       Future simulation logic
  main.py               Compatibility entry point
frontend/
  src/app/              Next.js app shell and global styles
  src/components/       Dashboard and client-rendered Leaflet map
data/
  raw/                  Ignored local source datasets
  processed/            Generated population GeoJSON and metadata
```

## Checks

From `backend/`, run `python -m unittest discover -s tests -v` for network-free ingestion checks. From `frontend/`, run `npm run lint`, `npm run typecheck`, and `npm run build`. The root `.gitignore` excludes local environments, dependencies, build output, secrets, and raw datasets.
