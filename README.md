# Disaster Healthcare Simulator

An experimental Los Angeles County MVP scaffold for exploring how wildfire and earthquake scenarios may affect healthcare demand and hospital capacity. The current version provides a FastAPI health endpoint and a map based dashboard; it does not include simulation logic or hospital, population, or incident datasets.

## Requirements

- Python 3.12 and the existing backend dependencies in `backend/requirements.txt`
- Node.js and npm

## Run locally (PowerShell)

Open two PowerShell terminals from the repository root.

### Backend

```powershell
cd backend
..\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload
```

If your virtual environment is located at the repository root instead, activate it with `.\.venv\Scripts\Activate.ps1` before changing directories. The API is available at `http://localhost:8000`; its health check is `http://localhost:8000/api/health` and interactive API docs are at `http://localhost:8000/docs`.

The backend accepts a comma-separated `FRONTEND_ORIGINS` environment variable. By default, CORS allows `http://localhost:3000` and `http://127.0.0.1:3000`.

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
    data_ingestion.py   Future CSV, JSON, and GeoJSON loading
    simulation.py       Future simulation logic
  main.py               Compatibility entry point
frontend/
  src/app/              Next.js app shell and global styles
  src/components/       Dashboard and client-rendered Leaflet map
data/
  raw/                  Ignored local source datasets
  processed/            Local derived data
```

## Checks

From `frontend/`, run `npm run lint` and `npm run typecheck`. The root `.gitignore` excludes local environments, dependencies, build output, secrets, and raw datasets.
