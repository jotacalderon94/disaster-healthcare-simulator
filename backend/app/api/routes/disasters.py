"""Read-only registry of precomputed historical disaster scenarios."""

import json

from fastapi import APIRouter, HTTPException

from app.earthquake_ingestion import SCENARIO_INDEX_PATH

router = APIRouter(prefix="/disasters")


@router.get("/earthquakes")
def earthquake_scenarios() -> dict[str, object]:
    """List validated historical earthquake scenarios available for analysis."""
    if not SCENARIO_INDEX_PATH.is_file():
        raise HTTPException(
            status_code=503,
            detail="Processed earthquake scenarios are unavailable. Run python -m app.earthquake_ingestion first.",
        )
    try:
        return json.loads(SCENARIO_INDEX_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(
            status_code=503,
            detail="The processed earthquake scenario index could not be read. Regenerate the scenarios.",
        ) from None
