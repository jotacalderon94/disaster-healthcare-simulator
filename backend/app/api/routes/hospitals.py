"""Read-only endpoints for the generated HCAI hospital layer."""

import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.hospital_ingestion import HOSPITAL_GEOJSON_PATH, HOSPITAL_METADATA_PATH

router = APIRouter(prefix="/hospitals")


@router.get("", response_class=FileResponse)
def hospitals_geojson() -> FileResponse:
    """Serve the preprocessed point layer without reading the source workbook."""
    if not HOSPITAL_GEOJSON_PATH.is_file():
        raise HTTPException(
            status_code=503,
            detail="Processed hospital GeoJSON is unavailable. Run python -m app.hospital_ingestion first.",
        )
    return FileResponse(path=HOSPITAL_GEOJSON_PATH, media_type="application/geo+json")


@router.get("/summary")
def hospitals_summary() -> dict[str, object]:
    """Return persisted hospital counts and data quality metadata."""
    if not HOSPITAL_METADATA_PATH.is_file():
        raise HTTPException(
            status_code=503,
            detail="Processed hospital metadata is unavailable. Run python -m app.hospital_ingestion first.",
        )
    try:
        return json.loads(HOSPITAL_METADATA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(
            status_code=503,
            detail="Processed hospital metadata could not be read. Rerun the hospital ingestion command.",
        ) from None
