"""Read-only access to the audited Palisades routing artifact."""

import json

from fastapi import APIRouter, HTTPException

from app.palisades_ingestion import RESULT_PATH

router = APIRouter(prefix="/simulations/accessibility")


@router.get("/palisades-20250108")
def palisades_accessibility() -> dict:
    try:
        result = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
        if not isinstance(result, dict) or result.get("schema_version") != 1:
            raise ValueError("Unsupported accessibility artifact.")
        return result
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="Palisades accessibility data is unavailable. Run python -m app.palisades_ingestion with the documented source files.") from None
