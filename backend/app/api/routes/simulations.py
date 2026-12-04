"""Endpoints for precomputed and future dynamic exposure analyses."""

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.data_ingestion import POPULATION_GEOJSON_PATH
from app.earthquake_ingestion import PROCESSED_DIR, SCENARIO_INDEX_PATH
from app.hospital_ingestion import HOSPITAL_GEOJSON_PATH
from app.hospital_capacity import (
    HospitalCapacityDataError,
    HospitalCapacityRequest,
    HospitalCapacityResponse,
    calculate_hospital_capacity,
)
from app.medical_demand import (
    MedicalDemandDataError,
    MedicalDemandError,
    MedicalDemandRequest,
    MedicalDemandResponse,
    calculate_medical_demand,
)
from app.network_assessment import (
    NetworkAssessmentRequest,
    NetworkAssessmentResponse,
    calculate_network_assessment,
)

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


def _read_json_artifact(path, label: str) -> dict[str, object]:
    if not path.is_file():
        raise HTTPException(status_code=503, detail=f"Processed {label} is unavailable.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=503, detail=f"Processed {label} could not be read.") from None
    if not isinstance(value, dict):
        raise HTTPException(status_code=503, detail=f"Processed {label} has an invalid schema.")
    return value


@router.post("/medical-demand", response_model=MedicalDemandResponse)
def medical_demand(request: MedicalDemandRequest) -> MedicalDemandResponse:
    """Return deterministic tract-level healthcare demand estimates."""
    population = _read_json_artifact(POPULATION_GEOJSON_PATH, "population GeoJSON")
    event_ids: set[str] = set()
    if request.event_id:
        event_ids.add(request.event_id)
    if request.historical_reference:
        event_ids.add(request.historical_reference.reference_event_id)

    registry: dict[str, object] = {}
    if event_ids:
        registry = _read_json_artifact(SCENARIO_INDEX_PATH, "earthquake scenario registry")
        scenarios = registry.get("supported_scenarios")
        if not isinstance(scenarios, list):
            raise HTTPException(status_code=503, detail="Processed earthquake scenario registry has an invalid schema.")
        supported = {
            scenario.get("event_id")
            for scenario in scenarios
            if isinstance(scenario, dict)
        }
        unknown = sorted(event_ids - supported)
        if unknown:
            raise HTTPException(status_code=404, detail=f"Unknown historical earthquake event ID: {unknown[0]}")

    exposure_artifacts: dict[str, dict[str, object]] = {}
    if request.geographic_distribution == "earthquake_exposure_weighted":
        for event_id in event_ids:
            artifact = _read_json_artifact(PROCESSED_DIR / f"{event_id}.json", f"earthquake exposure {event_id}")
            exposure_artifacts[event_id] = artifact

    try:
        result = calculate_medical_demand(
            request,
            population,
            exposure_artifacts,
            scenario_registry=registry,
        )
        return MedicalDemandResponse.model_validate(result)
    except MedicalDemandDataError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    except MedicalDemandError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.post("/hospital-capacity", response_model=HospitalCapacityResponse)
def hospital_capacity(request: HospitalCapacityRequest) -> HospitalCapacityResponse:
    """Return deterministic HCAI-based capacity estimates and interventions."""
    hospitals = _read_json_artifact(HOSPITAL_GEOJSON_PATH, "hospital GeoJSON")
    try:
        result = calculate_hospital_capacity(request, hospitals)
        return HospitalCapacityResponse.model_validate(result)
    except HospitalCapacityDataError as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.post("/network-assessment", response_model=NetworkAssessmentResponse)
def network_assessment(request: NetworkAssessmentRequest) -> NetworkAssessmentResponse:
    """Compare common medical demand with baseline, disrupted, and mitigated resources."""
    population = _read_json_artifact(POPULATION_GEOJSON_PATH, "population GeoJSON")
    hospitals = _read_json_artifact(HOSPITAL_GEOJSON_PATH, "hospital GeoJSON")
    event_ids: set[str] = set()
    if request.demand.event_id:
        event_ids.add(request.demand.event_id)
    if request.demand.historical_reference:
        event_ids.add(request.demand.historical_reference.reference_event_id)
    registry: dict[str, object] = {}
    exposure_artifacts: dict[str, dict[str, object]] = {}
    if event_ids:
        registry = _read_json_artifact(SCENARIO_INDEX_PATH, "earthquake scenario registry")
        scenarios = registry.get("supported_scenarios")
        if not isinstance(scenarios, list):
            raise HTTPException(status_code=503, detail="Processed earthquake scenario registry has an invalid schema.")
        supported = {scenario.get("event_id") for scenario in scenarios if isinstance(scenario, dict)}
        unknown = sorted(event_ids - supported)
        if unknown:
            raise HTTPException(status_code=404, detail=f"Unknown historical earthquake event ID: {unknown[0]}")
        if request.demand.geographic_distribution == "earthquake_exposure_weighted":
            for event_id in event_ids:
                exposure_artifacts[event_id] = _read_json_artifact(
                    PROCESSED_DIR / f"{event_id}.json", f"earthquake exposure {event_id}"
                )
    try:
        result = calculate_network_assessment(
            request, population, exposure_artifacts, hospitals, scenario_registry=registry,
        )
        return NetworkAssessmentResponse.model_validate(result)
    except (MedicalDemandDataError, HospitalCapacityDataError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from None
    except (MedicalDemandError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
