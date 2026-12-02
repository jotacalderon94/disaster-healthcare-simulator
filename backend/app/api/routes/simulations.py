"""Endpoints for precomputed and future dynamic exposure analyses."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.earthquake_ingestion import PROCESSED_DIR, SCENARIO_INDEX_PATH

router = APIRouter(prefix="/simulations")


class ExposureRequest(BaseModel):
    disaster_type: Literal["earthquake", "wildfire"]
    event_id: str = Field(min_length=1, max_length=64)


@router.post("/exposure")
def exposure(request: ExposureRequest) -> dict[str, object]:
    """Return an offline precomputed exposure result for a supported event."""
    if request.disaster_type == "wildfire":
        raise HTTPException(
            status_code=501,
            detail="Wildfire exposure is not implemented yet. Only historical earthquake scenarios are available.",
        )
    if not SCENARIO_INDEX_PATH.is_file():
        raise HTTPException(
            status_code=503,
            detail="Processed earthquake exposure scenarios are unavailable. Regenerate the scenario artifacts.",
        )
    try:
        index = json.loads(SCENARIO_INDEX_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=503, detail="The processed earthquake scenario index could not be read.") from None

    supported_ids = {scenario.get("event_id") for scenario in index.get("supported_scenarios", [])}
    if request.event_id not in supported_ids:
        raise HTTPException(status_code=404, detail=f"Unknown historical earthquake event ID: {request.event_id}")

    # Only index-approved IDs become filenames; this prevents path traversal.
    artifact_path = PROCESSED_DIR / f"{request.event_id}.json"
    if not artifact_path.is_file():
        raise HTTPException(status_code=503, detail=f"Exposure result for {request.event_id} is unavailable.")
    try:
        return json.loads(artifact_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=503, detail=f"Exposure result for {request.event_id} could not be read.") from None
