"""Read-only endpoints for the generated tract population layer."""

import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.data_ingestion import POPULATION_GEOJSON_PATH, POPULATION_METADATA_PATH

router = APIRouter(prefix="/population")


@router.get("/tracts", response_class=FileResponse)
def population_tracts() -> FileResponse:
    """Return the preprocessed tract GeoJSON without calling the Census API."""
    if not POPULATION_GEOJSON_PATH.is_file():
        raise HTTPException(
            status_code=503,
            detail="Processed population GeoJSON is unavailable. Run the population ingestion command first.",
        )
    return FileResponse(
        path=POPULATION_GEOJSON_PATH,
        media_type="application/geo+json",
    )


@router.get("/summary")
def population_summary() -> dict[str, object]:
    """Return persisted summary statistics and quality metadata."""
    if not POPULATION_METADATA_PATH.is_file():
        raise HTTPException(
            status_code=503,
            detail="Processed population metadata is unavailable. Run the population ingestion command first.",
        )
    try:
        return json.loads(POPULATION_METADATA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(
            status_code=503,
            detail="Processed population metadata could not be read. Rerun the population ingestion command.",
        ) from None
