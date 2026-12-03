"""Deterministic tract-level medical demand scenarios.

This module transforms existing tract population and precomputed earthquake
exposure into expected patient counts. It does not model hospitals, capacity,
eligibility, routing, or patient assignment.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SEVERITY_CATEGORIES = ("ed_only", "acute_inpatient", "critical_inpatient")
INTENSITY_BIN_IDS = (
    "mmi_below_4_5",
    "mmi_4_5_to_5_5",
    "mmi_5_5_to_6_5",
    "mmi_6_5_to_7_5",
    "mmi_7_5_to_8_5",
    "mmi_8_5_and_above",
)
DEFAULT_INTENSITY_WEIGHTS = {
    "mmi_below_4_5": 0.0,
    "mmi_4_5_to_5_5": 1.0,
    "mmi_5_5_to_6_5": 2.0,
    "mmi_6_5_to_7_5": 5.0,
    "mmi_7_5_to_8_5": 15.0,
    "mmi_8_5_and_above": 40.0,
}
DEFAULT_SEVERITY_DISTRIBUTION = {
    "ed_only": 0.80,
    "acute_inpatient": 0.17,
    "critical_inpatient": 0.03,
}
DEFAULT_ARRIVAL_DISTRIBUTION = [
    {"bucket_id": "0_6_hours", "start_hour": 0.0, "end_hour": 6.0, "proportion": 0.40},
    {"bucket_id": "6_12_hours", "start_hour": 6.0, "end_hour": 12.0, "proportion": 0.25},
    {"bucket_id": "12_24_hours", "start_hour": 12.0, "end_hour": 24.0, "proportion": 0.20},
    {"bucket_id": "24_48_hours", "start_hour": 24.0, "end_hour": 48.0, "proportion": 0.15},
]
PROBABILITY_TOLERANCE = 1e-9
NUMERIC_TOLERANCE = 1e-7


class MedicalDemandError(ValueError):
    """A valid dataset cannot support the requested allocation."""


class MedicalDemandDataError(RuntimeError):
    """A required processed input is malformed or inconsistent."""


def _finite_nonnegative(value: float, label: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be finite and nonnegative.")
    return number


class ArrivalBucket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket_id: str = Field(min_length=1, max_length=40)
    start_hour: float = Field(ge=0)
    end_hour: float = Field(gt=0)
    proportion: float = Field(ge=0)

    @field_validator("start_hour", "end_hour", "proportion")
    @classmethod
    def finite_numbers(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Arrival bucket values must be finite.")
        return value

    @model_validator(mode="after")
    def positive_interval(self) -> "ArrivalBucket":
        if self.end_hour <= self.start_hour:
            raise ValueError("Arrival bucket end_hour must be greater than start_hour.")
        return self


class HistoricalReference(BaseModel):
    """Caller-supplied historical observation or explicitly labeled scenario anchor."""

    model_config = ConfigDict(extra="forbid")

    reference_value_patients: float = Field(ge=0)
    demand_basis: Literal["people_needing_medical_attention", "patients_seeking_care"]
    source_reference: str = Field(min_length=1, max_length=500)
    reference_event_id: str = Field(min_length=1, max_length=64)
    geographic_coverage: str = Field(min_length=1, max_length=250)
    observation_period: str = Field(min_length=1, max_length=250)
    outcome_measured: str = Field(min_length=1, max_length=250)
    known_limitations: list[str] = Field(min_length=1, max_length=30)
    verified: bool = False

    @field_validator("reference_value_patients")
    @classmethod
    def finite_reference_value(cls, value: float) -> float:
        return _finite_nonnegative(value, "reference_value_patients")

    @field_validator(
        "source_reference",
        "reference_event_id",
        "geographic_coverage",
        "observation_period",
        "outcome_measured",
    )
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Historical reference metadata fields cannot be blank.")
        return cleaned

    @field_validator("known_limitations")
    @classmethod
    def clean_limitations(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if value.strip()]
        if not cleaned:
            raise ValueError("At least one known limitation must be recorded.")
        return cleaned


class MedicalDemandRequest(BaseModel):
    """Validated input contract for the medical-demand endpoint."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["historical_reference", "custom_stress_test"]
    event_id: str | None = Field(default=None, min_length=1, max_length=64)
    geographic_distribution: Literal["earthquake_exposure_weighted", "population_weighted"] = (
        "earthquake_exposure_weighted"
    )
    total_patients: float | None = Field(default=None, ge=0)
    historical_reference: HistoricalReference | None = None
    demand_multiplier: float = Field(default=1.0, ge=0)
    scale_by_relative_exposure: bool = False
    intensity_weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_INTENSITY_WEIGHTS))
    severity_distribution: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_SEVERITY_DISTRIBUTION)
    )
    arrival_distribution: list[ArrivalBucket] = Field(
        default_factory=lambda: [ArrivalBucket(**item) for item in DEFAULT_ARRIVAL_DISTRIBUTION],
        min_length=1,
        max_length=24,
    )
    time_horizon_hours: float = Field(default=48.0, gt=0)
    care_seeking_fraction: float | None = Field(default=None, ge=0, le=1)

    @field_validator("total_patients", "demand_multiplier", "time_horizon_hours", "care_seeking_fraction")
    @classmethod
    def finite_optional_numbers(cls, value: float | None, info: Any) -> float | None:
        if value is None:
            return value
        if not math.isfinite(value):
            raise ValueError(f"{info.field_name} must be finite.")
        if info.field_name != "care_seeking_fraction" and value < 0:
            raise ValueError(f"{info.field_name} must be nonnegative.")
        return value

    @field_validator("intensity_weights")
    @classmethod
    def validate_intensity_weights(cls, values: dict[str, float]) -> dict[str, float]:
        if set(values) != set(INTENSITY_BIN_IDS):
            raise ValueError(f"intensity_weights must provide exactly these bins: {', '.join(INTENSITY_BIN_IDS)}")
        result = {key: _finite_nonnegative(value, f"intensity_weights.{key}") for key, value in values.items()}
        return result

    @field_validator("severity_distribution")
    @classmethod
    def validate_severity_distribution(cls, values: dict[str, float]) -> dict[str, float]:
        if set(values) != set(SEVERITY_CATEGORIES):
            raise ValueError(f"severity_distribution must provide exactly: {', '.join(SEVERITY_CATEGORIES)}")
        result = {key: _finite_nonnegative(value, f"severity_distribution.{key}") for key, value in values.items()}
        total = math.fsum(result.values())
        if not math.isclose(total, 1.0, rel_tol=0, abs_tol=PROBABILITY_TOLERANCE):
            raise ValueError("severity_distribution proportions must sum to 1.")
        return {key: value / total for key, value in result.items()}

    @model_validator(mode="after")
    def validate_scenario_contract(self) -> "MedicalDemandRequest":
        if self.mode == "historical_reference":
            if self.event_id is None:
                raise ValueError("historical_reference mode requires event_id for the target earthquake.")
            if self.geographic_distribution != "earthquake_exposure_weighted":
                raise ValueError("historical_reference mode requires earthquake_exposure_weighted distribution.")
            if self.historical_reference is None:
                raise ValueError("historical_reference mode requires an explicit historical_reference object.")
            if self.total_patients is not None:
                raise ValueError("Use historical_reference.reference_value_patients in historical_reference mode.")
            if self.historical_reference.demand_basis == "people_needing_medical_attention":
                if self.care_seeking_fraction is None:
                    raise ValueError("care_seeking_fraction is required when the reference counts people needing care.")
            elif self.care_seeking_fraction is not None:
                raise ValueError("Do not apply care_seeking_fraction to a reference already counting patients seeking care.")
        else:
            if self.total_patients is None:
                raise ValueError("custom_stress_test mode requires total_patients.")
            if self.historical_reference is not None:
                raise ValueError("historical_reference is only valid in historical_reference mode.")
            if self.demand_multiplier != 1.0 or self.scale_by_relative_exposure:
                raise ValueError("demand_multiplier and relative exposure scaling apply only to historical_reference mode.")
            if self.care_seeking_fraction is not None:
                raise ValueError("Custom total_patients already represent patients seeking care; do not apply a care-seeking fraction.")
            if self.geographic_distribution == "earthquake_exposure_weighted" and self.event_id is None:
                raise ValueError("earthquake_exposure_weighted custom scenarios require event_id.")

        if not math.isfinite(self.time_horizon_hours):
            raise ValueError("time_horizon_hours must be finite.")
        if self.time_horizon_hours != 48.0 and "arrival_distribution" not in self.model_fields_set:
            raise ValueError("A non-default time_horizon_hours requires a compatible arrival_distribution.")

        previous_end = 0.0
        bucket_ids: set[str] = set()
        for index, bucket in enumerate(self.arrival_distribution):
            if bucket.bucket_id in bucket_ids:
                raise ValueError("arrival_distribution bucket_id values must be unique.")
            bucket_ids.add(bucket.bucket_id)
            if not math.isclose(bucket.start_hour, previous_end, rel_tol=0, abs_tol=PROBABILITY_TOLERANCE):
                raise ValueError("arrival_distribution buckets must be ordered, contiguous, and cover the full horizon from hour 0.")
            if index and bucket.start_hour < self.arrival_distribution[index - 1].end_hour:
                raise ValueError("arrival_distribution buckets cannot overlap.")
            previous_end = bucket.end_hour
        if not math.isclose(previous_end, self.time_horizon_hours, rel_tol=0, abs_tol=PROBABILITY_TOLERANCE):
            raise ValueError("arrival_distribution must cover the configured time_horizon_hours.")
        arrival_total = math.fsum(bucket.proportion for bucket in self.arrival_distribution)
        if not math.isclose(arrival_total, 1.0, rel_tol=0, abs_tol=PROBABILITY_TOLERANCE):
            raise ValueError("arrival_distribution proportions must sum to 1.")
        self.arrival_distribution = [
            bucket.model_copy(update={"proportion": bucket.proportion / arrival_total})
            for bucket in self.arrival_distribution
        ]
        return self


class MedicalDemandTractResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    GEOID: str
    population_estimate: float = Field(ge=0)
    weighted_exposure_score: float | None = Field(default=None, ge=0)
    exposure_status: Literal[
        "not_applicable_population_weighted",
        "covered",
        "partially_covered",
        "outside_valid_coverage_unknown",
        "excluded_geometry",
    ]
    exposure_coverage_fraction: float | None = Field(default=None, ge=0, le=1)
    population_outside_shakemap_coverage: float | None = Field(default=None, ge=0)
    excluded_population_estimate: float | None = Field(default=None, ge=0)
    demand_total: float = Field(ge=0)
    demand_by_severity: list[float]
    demand_by_arrival_bucket: list[float]
    demand_by_severity_and_arrival: list[float]

    @field_validator("population_estimate", "weighted_exposure_score", "exposure_coverage_fraction", "population_outside_shakemap_coverage", "excluded_population_estimate", "demand_total")
    @classmethod
    def finite_response_numbers(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("Medical-demand response values must be finite.")
        return value

    @field_validator("demand_by_severity", "demand_by_arrival_bucket", "demand_by_severity_and_arrival")
    @classmethod
    def finite_nonnegative_response_arrays(cls, values: list[float]) -> list[float]:
        if any(not math.isfinite(value) or value < 0 for value in values):
            raise ValueError("Medical-demand response arrays must contain finite nonnegative values.")
        return values


class EventSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    name: str | None
    event_timestamp: str | None
    magnitude: float | None
    magnitude_type: str | None
    depth_km: float | None
    epicenter: dict[str, float] | None


class ScenarioMetadataResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_id: str
    mode: Literal["historical_reference", "custom_stress_test"]
    calibration_status: str
    demand_basis: str


class MedicalDemandCoverageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["not_applicable_population_weighted", "incomplete", "complete"]
    total_population_estimate: float = Field(ge=0)
    population_with_valid_shakemap_exposure: float | None = Field(default=None, ge=0)
    population_outside_shakemap_coverage: float | None = Field(default=None, ge=0)
    population_outside_shakemap_coverage_percent: float | None = Field(default=None, ge=0)
    excluded_population_estimate: float | None = Field(default=None, ge=0)
    county_area_covered_percent: float | None = Field(default=None, ge=0, le=100)
    uncovered_or_excluded_population_is_zero: bool | None
    allocation_scope: str | None = None

    @field_validator(
        "total_population_estimate",
        "population_with_valid_shakemap_exposure",
        "population_outside_shakemap_coverage",
        "population_outside_shakemap_coverage_percent",
        "excluded_population_estimate",
        "county_area_covered_percent",
    )
    @classmethod
    def finite_coverage_values(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("Coverage values must be finite.")
        return value


class MedicalDemandParametersResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time_horizon_hours: float = Field(gt=0)
    intensity_weights: dict[str, float] | None
    severity_distribution: dict[Literal["ed_only", "acute_inpatient", "critical_inpatient"], float]
    arrival_distribution: list[ArrivalBucket]
    demand_multiplier: float | None
    scale_by_relative_exposure: bool
    relative_weighted_exposure_ratio: float | None
    target_weighted_population_exposure: float | None
    care_seeking_fraction: float | None


class HistoricalReferenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference_value_patients: float = Field(ge=0)
    demand_basis: Literal["people_needing_medical_attention", "patients_seeking_care"]
    source_reference: str
    reference_event_id: str
    geographic_coverage: str
    observation_period: str
    outcome_measured: str
    known_limitations: list[str]
    verified: bool
    verification_interpretation: str
    reference_event: EventSummaryResponse


class MedicalDemandResponse(BaseModel):
    """Validated response schema returned by the medical-demand API."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str
    scenario_metadata: ScenarioMetadataResponse
    mode: Literal["historical_reference", "custom_stress_test"]
    event: EventSummaryResponse | None
    geographic_distribution: Literal["earthquake_exposure_weighted", "population_weighted"]
    total_estimated_medical_demand: float = Field(ge=0)
    total_estimated_medical_need: float | None = Field(default=None, ge=0)
    demand_totals_by_severity: dict[Literal["ed_only", "acute_inpatient", "critical_inpatient"], float]
    demand_totals_by_arrival_bucket: dict[str, float]
    demand_totals_by_severity_and_arrival: dict[
        Literal["ed_only", "acute_inpatient", "critical_inpatient"], dict[str, float]
    ]
    severity_category_order: list[Literal["ed_only", "acute_inpatient", "critical_inpatient"]]
    arrival_bucket_order: list[ArrivalBucket]
    demand_by_tract: list[MedicalDemandTractResponse]
    coverage: MedicalDemandCoverageResponse
    parameters_used: MedicalDemandParametersResponse
    historical_reference: HistoricalReferenceResponse | None
    assumptions_and_warnings: list[str]
    conservation: dict[str, float]

    @field_validator(
        "total_estimated_medical_demand",
        "total_estimated_medical_need",
        "demand_totals_by_severity",
        "demand_totals_by_arrival_bucket",
        "demand_totals_by_severity_and_arrival",
        "conservation",
    )
    @classmethod
    def finite_aggregate_values(cls, value: Any) -> Any:
        if isinstance(value, (int, float)) and not math.isfinite(value):
            raise ValueError("Medical-demand aggregate values must be finite.")
        if isinstance(value, dict):
            for nested in value.values():
                if isinstance(nested, dict):
                    if any(not math.isfinite(number) or number < 0 for number in nested.values()):
                        raise ValueError("Medical-demand aggregate values must be finite and nonnegative.")
                elif not math.isfinite(nested) or nested < 0:
                    raise ValueError("Medical-demand aggregate values must be finite and nonnegative.")
        return value

    @model_validator(mode="after")
    def validate_response_conservation(self) -> "MedicalDemandResponse":
        severity_count = len(self.severity_category_order)
        arrival_count = len(self.arrival_bucket_order)
        arrival_ids = [bucket.bucket_id for bucket in self.arrival_bucket_order]
        if severity_count != 3 or len(set(self.severity_category_order)) != severity_count:
            raise ValueError("Response must contain each unique patient severity category exactly once.")
        if len(set(arrival_ids)) != arrival_count:
            raise ValueError("Response arrival bucket identifiers must be unique.")
        if set(self.demand_totals_by_severity) != set(self.severity_category_order):
            raise ValueError("Response severity totals must match severity_category_order.")
        if set(self.demand_totals_by_arrival_bucket) != set(arrival_ids):
            raise ValueError("Response arrival totals must match arrival_bucket_order.")
        if set(self.demand_totals_by_severity_and_arrival) != set(self.severity_category_order):
            raise ValueError("Response joint totals must include every severity category.")
        if any(set(values) != set(arrival_ids) for values in self.demand_totals_by_severity_and_arrival.values()):
            raise ValueError("Response joint totals must include every arrival bucket for each severity.")

        def require_close(actual: float, expected: float, label: str) -> None:
            if not math.isclose(actual, expected, rel_tol=0, abs_tol=max(1e-7, abs(expected) * 1e-10)):
                raise ValueError(f"Medical-demand response conservation check failed for {label}.")

        tract_geoids: set[str] = set()
        tract_severity_totals = [0.0] * severity_count
        tract_arrival_totals = [0.0] * arrival_count
        tract_joint_totals = [0.0] * (severity_count * arrival_count)
        for tract in self.demand_by_tract:
            if tract.GEOID in tract_geoids:
                raise ValueError(f"Response contains duplicate tract GEOID {tract.GEOID}.")
            tract_geoids.add(tract.GEOID)
            if len(tract.demand_by_severity) != severity_count:
                raise ValueError(f"Tract {tract.GEOID} severity vector has an invalid length.")
            if len(tract.demand_by_arrival_bucket) != arrival_count:
                raise ValueError(f"Tract {tract.GEOID} arrival vector has an invalid length.")
            if len(tract.demand_by_severity_and_arrival) != severity_count * arrival_count:
                raise ValueError(f"Tract {tract.GEOID} joint severity/arrival vector has an invalid length.")
            require_close(math.fsum(tract.demand_by_severity), tract.demand_total, f"tract {tract.GEOID} severity")
            require_close(math.fsum(tract.demand_by_arrival_bucket), tract.demand_total, f"tract {tract.GEOID} arrival")
            require_close(math.fsum(tract.demand_by_severity_and_arrival), tract.demand_total, f"tract {tract.GEOID} joint")
            for index, value in enumerate(tract.demand_by_severity):
                tract_severity_totals[index] += value
            for index, value in enumerate(tract.demand_by_arrival_bucket):
                tract_arrival_totals[index] += value
            for index, value in enumerate(tract.demand_by_severity_and_arrival):
                tract_joint_totals[index] += value

        for index, severity in enumerate(self.severity_category_order):
            require_close(tract_severity_totals[index], self.demand_totals_by_severity[severity], f"severity {severity}")
            for arrival_index, bucket_id in enumerate(arrival_ids):
                joint_index = index * arrival_count + arrival_index
                require_close(
                    tract_joint_totals[joint_index],
                    self.demand_totals_by_severity_and_arrival[severity][bucket_id],
                    f"joint {severity}/{bucket_id}",
                )
        for index, bucket_id in enumerate(arrival_ids):
            require_close(tract_arrival_totals[index], self.demand_totals_by_arrival_bucket[bucket_id], f"arrival {bucket_id}")

        expected = self.total_estimated_medical_demand
        for key in (
            "tract_demand_sum",
            "severity_demand_sum",
            "arrival_demand_sum",
            "severity_arrival_demand_sum",
        ):
            if key not in self.conservation:
                raise ValueError(f"Medical-demand response conservation check failed for {key}.")
            require_close(self.conservation[key], expected, key)
        return self


def _finite_population(value: Any, geoid: str) -> float:
    try:
        population = float(value)
    except (TypeError, ValueError):
        raise MedicalDemandDataError(f"Tract {geoid} has a non-numeric population estimate.") from None
    if not math.isfinite(population) or population < 0:
        raise MedicalDemandDataError(f"Tract {geoid} has an invalid population estimate.")
    return population


def _read_population_tracts(population_geojson: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(population_geojson, dict):
        raise MedicalDemandDataError("Processed population data is not a GeoJSON FeatureCollection.")
    features = population_geojson.get("features")
    if population_geojson.get("type") != "FeatureCollection" or not isinstance(features, list) or not features:
        raise MedicalDemandDataError("Processed population data is not a non-empty GeoJSON FeatureCollection.")
    tracts = []
    seen: set[str] = set()
    for feature in features:
        if not isinstance(feature, dict):
            raise MedicalDemandDataError("A population tract feature has an invalid schema.")
        properties = feature.get("properties", {})
        if not isinstance(properties, dict):
            raise MedicalDemandDataError("A population tract has invalid properties.")
        geoid = properties.get("GEOID")
        if not isinstance(geoid, str) or not geoid:
            raise MedicalDemandDataError("A population tract is missing its GEOID.")
        if geoid in seen:
            raise MedicalDemandDataError(f"Population data contains duplicate GEOID {geoid}.")
        seen.add(geoid)
        tracts.append({
            "geoid": geoid,
            "population_estimate": _finite_population(properties.get("population_estimate"), geoid),
        })
    return tracts


def _event_population_rows(
    event_id: str,
    artifact: dict[str, Any],
    population_by_geoid: dict[str, float],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    event = artifact.get("event") if isinstance(artifact, dict) else None
    population_exposure = artifact.get("population_exposure") if isinstance(artifact, dict) else None
    rows = population_exposure.get("tract_results") if isinstance(population_exposure, dict) else None
    if not isinstance(event, dict) or event.get("event_id") != event_id or not isinstance(rows, list):
        raise MedicalDemandDataError(f"Earthquake exposure artifact {event_id} has an invalid event or tract schema.")
    by_geoid: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise MedicalDemandDataError(f"Earthquake exposure artifact {event_id} contains an invalid tract record.")
        geoid = row.get("geoid")
        if not isinstance(geoid, str) or geoid not in population_by_geoid or geoid in by_geoid:
            raise MedicalDemandDataError(f"Earthquake exposure artifact {event_id} has a missing, unknown, or duplicate tract GEOID.")
        tract_population = _finite_population(row.get("population_estimate"), geoid)
        expected_population = population_by_geoid[geoid]
        if not math.isclose(tract_population, expected_population, rel_tol=1e-9, abs_tol=1e-6):
            raise MedicalDemandDataError(f"Earthquake exposure population does not match ACS population for tract {geoid}.")
        bins = row.get("population_by_intensity")
        if not isinstance(bins, list) or len(bins) != len(INTENSITY_BIN_IDS):
            raise MedicalDemandDataError(f"Earthquake exposure tract {geoid} does not have the expected MMI bins.")
        finite_bins = [_finite_population(value, geoid) for value in bins]
        outside = _finite_population(row.get("population_outside_shakemap_coverage"), geoid)
        excluded = _finite_population(row.get("excluded_population_estimate"), geoid)
        if not math.isclose(math.fsum(finite_bins) + outside + excluded, tract_population, rel_tol=1e-9, abs_tol=1e-5):
            raise MedicalDemandDataError(f"Earthquake exposure population does not conserve for tract {geoid}.")
        coverage_fraction = row.get("coverage_fraction")
        if coverage_fraction is not None:
            coverage_fraction = float(coverage_fraction)
            if not math.isfinite(coverage_fraction) or not 0 <= coverage_fraction <= 1 + NUMERIC_TOLERANCE:
                raise MedicalDemandDataError(f"Earthquake exposure has an invalid coverage_fraction for tract {geoid}.")
        by_geoid[geoid] = {
            "population_by_intensity": finite_bins,
            "population_outside_shakemap_coverage": outside,
            "excluded_population_estimate": excluded,
            "coverage_fraction": coverage_fraction,
        }
    if set(by_geoid) != set(population_by_geoid):
        missing = len(set(population_by_geoid) - set(by_geoid))
        raise MedicalDemandDataError(f"Earthquake exposure artifact {event_id} is missing {missing} population tracts.")
    coverage = artifact.get("coverage", {})
    return by_geoid, event, coverage if isinstance(coverage, dict) else {}


def _event_weighted_population(
    tract_rows: list[dict[str, Any]],
    exposure_rows: dict[str, dict[str, Any]],
    weights: dict[str, float],
) -> tuple[list[float], float, dict[str, float]]:
    scores: list[float] = []
    coverage_totals = {
        "population_outside_shakemap_coverage": 0.0,
        "excluded_population_estimate": 0.0,
        "population_with_valid_shakemap_exposure": 0.0,
    }
    ordered_weights = [weights[bin_id] for bin_id in INTENSITY_BIN_IDS]
    for tract in tract_rows:
        exposure = exposure_rows[tract["geoid"]]
        score = math.fsum(pop * weight for pop, weight in zip(exposure["population_by_intensity"], ordered_weights, strict=True))
        scores.append(score)
        outside = exposure["population_outside_shakemap_coverage"]
        excluded = exposure["excluded_population_estimate"]
        coverage_totals["population_outside_shakemap_coverage"] += outside
        coverage_totals["excluded_population_estimate"] += excluded
        coverage_totals["population_with_valid_shakemap_exposure"] += max(tract["population_estimate"] - outside - excluded, 0.0)
    return scores, math.fsum(scores), coverage_totals


def _event_summary(event: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": event.get("event_id"),
        "name": event.get("name"),
        "event_timestamp": event.get("event_timestamp"),
        "magnitude": event.get("magnitude"),
        "magnitude_type": event.get("magnitude_type"),
        "depth_km": event.get("depth_km"),
        "epicenter": event.get("epicenter"),
    }


def calculate_medical_demand(
    request: MedicalDemandRequest,
    population_geojson: dict[str, Any],
    exposure_artifacts: dict[str, dict[str, Any]],
    scenario_registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Calculate expected tract, severity, and arrival-bucket demand."""
    tract_rows = _read_population_tracts(population_geojson)
    population_by_geoid = {tract["geoid"]: tract["population_estimate"] for tract in tract_rows}
    population_total = math.fsum(population_by_geoid.values())
    event_cache: dict[str, tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, Any], list[float], float, dict[str, float]]] = {}

    def load_event(event_id: str) -> tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, Any], list[float], float, dict[str, float]]:
        if event_id in event_cache:
            return event_cache[event_id]
        artifact = exposure_artifacts.get(event_id)
        if artifact is None:
            raise MedicalDemandDataError(f"Exposure artifact {event_id} was not loaded.")
        rows, event, coverage = _event_population_rows(event_id, artifact, population_by_geoid)
        scores, total_score, coverage_population = _event_weighted_population(tract_rows, rows, request.intensity_weights)
        value = (rows, event, coverage, scores, total_score, coverage_population)
        event_cache[event_id] = value
        return value

    event: dict[str, Any] | None = None
    exposure_rows: dict[str, dict[str, Any]] | None = None
    coverage: dict[str, Any] = {}
    risk_scores: list[float]
    weighted_exposure_total: float | None = None
    exposure_population: dict[str, float] | None = None
    relative_exposure_ratio: float | None = None
    calibration_status: str | None = None
    historical_metadata: dict[str, Any] | None = None

    if request.geographic_distribution == "earthquake_exposure_weighted":
        assert request.event_id is not None
        exposure_rows, event, coverage, risk_scores, weighted_exposure_total, exposure_population = load_event(request.event_id)
    else:
        risk_scores = [tract["population_estimate"] for tract in tract_rows]

    if request.mode == "custom_stress_test":
        assert request.total_patients is not None
        total_demand = request.total_patients
        medical_need_total: float | None = None
        demand_basis = "additional_patients_seeking_care"
        calibration_status = "user_defined_stress_test"
    else:
        reference = request.historical_reference
        assert reference is not None and request.event_id is not None
        reference_rows, reference_event, _, _, reference_exposure_total, _ = load_event(reference.reference_event_id)
        del reference_rows
        if request.scale_by_relative_exposure:
            if reference_exposure_total <= 0:
                raise MedicalDemandError("Cannot scale from a reference earthquake with zero known weighted population exposure.")
            assert weighted_exposure_total is not None
            relative_exposure_ratio = weighted_exposure_total / reference_exposure_total
        else:
            relative_exposure_ratio = 1.0
        scaled_reference_value = reference.reference_value_patients * relative_exposure_ratio * request.demand_multiplier
        if reference.demand_basis == "people_needing_medical_attention":
            assert request.care_seeking_fraction is not None
            medical_need_total = scaled_reference_value
            total_demand = medical_need_total * request.care_seeking_fraction
        else:
            medical_need_total = None
            total_demand = scaled_reference_value
        demand_basis = reference.demand_basis
        calibration_status = "user_attested_historical_reference" if reference.verified else "assumption_based_unverified_reference"
        historical_metadata = {
            **reference.model_dump(),
            "verification_interpretation": (
                "Caller marked this observation verified; this service does not independently verify the source or value."
                if reference.verified
                else "Unverified caller-supplied scenario anchor; results are assumption-based, not historically calibrated."
            ),
            "reference_event": _event_summary(reference_event),
        }
    if not math.isfinite(total_demand) or total_demand < 0:
        raise MedicalDemandError("Estimated healthcare demand must be finite and nonnegative.")
    risk_total = math.fsum(risk_scores)
    if risk_total <= 0:
        if total_demand > 0:
            raise MedicalDemandError(
                "Total weighted exposure is zero; earthquake-weighted demand cannot be allocated. No uniform fallback is applied."
            )
        tract_totals = [0.0] * len(tract_rows)
    else:
        tract_totals = [total_demand * score / risk_total for score in risk_scores]
        positive_risk_indices = [index for index, score in enumerate(risk_scores) if score > 0]
        if positive_risk_indices:
            correction_index = positive_risk_indices[-1]
            tract_totals[correction_index] += total_demand - math.fsum(tract_totals)

    severity_values = [request.severity_distribution[key] for key in SEVERITY_CATEGORIES]
    arrival_values = [bucket.proportion for bucket in request.arrival_distribution]
    severity_totals = {
        severity: total_demand * request.severity_distribution[severity]
        for severity in SEVERITY_CATEGORIES
    }
    arrival_totals = {
        bucket.bucket_id: total_demand * bucket.proportion
        for bucket in request.arrival_distribution
    }
    joint_totals = {
        severity: {
            bucket.bucket_id: total_demand * request.severity_distribution[severity] * bucket.proportion
            for bucket in request.arrival_distribution
        }
        for severity in SEVERITY_CATEGORIES
    }

    tract_outputs = []
    for index, tract in enumerate(tract_rows):
        tract_total = tract_totals[index]
        exposure = exposure_rows.get(tract["geoid"]) if exposure_rows is not None else None
        if exposure is None:
            exposure_status = "not_applicable_population_weighted"
        elif exposure["excluded_population_estimate"] > NUMERIC_TOLERANCE:
            exposure_status = "excluded_geometry"
        elif exposure["coverage_fraction"] is None or exposure["coverage_fraction"] <= NUMERIC_TOLERANCE:
            exposure_status = "outside_valid_coverage_unknown"
        elif exposure["coverage_fraction"] < 1 - NUMERIC_TOLERANCE:
            exposure_status = "partially_covered"
        else:
            exposure_status = "covered"
        severity_by_tract = [tract_total * proportion for proportion in severity_values]
        arrival_by_tract = [tract_total * proportion for proportion in arrival_values]
        joint_by_tract = [
            tract_total * severity_proportion * arrival_proportion
            for severity_proportion in severity_values
            for arrival_proportion in arrival_values
        ]
        tract_outputs.append({
            "GEOID": tract["geoid"],
            "population_estimate": tract["population_estimate"],
            "weighted_exposure_score": risk_scores[index] if exposure is not None else None,
            "exposure_status": exposure_status,
            "exposure_coverage_fraction": exposure["coverage_fraction"] if exposure is not None else None,
            "population_outside_shakemap_coverage": (
                exposure["population_outside_shakemap_coverage"] if exposure is not None else None
            ),
            "excluded_population_estimate": exposure["excluded_population_estimate"] if exposure is not None else None,
            "demand_total": tract_total,
            "demand_by_severity": severity_by_tract,
            "demand_by_arrival_bucket": arrival_by_tract,
            "demand_by_severity_and_arrival": joint_by_tract,
        })

    incomplete_coverage = False
    coverage_summary: dict[str, Any]
    if exposure_population is None:
        coverage_summary = {
            "status": "not_applicable_population_weighted",
            "total_population_estimate": population_total,
            "population_with_valid_shakemap_exposure": None,
            "population_outside_shakemap_coverage": None,
            "excluded_population_estimate": None,
            "county_area_covered_percent": None,
            "uncovered_or_excluded_population_is_zero": None,
        }
    else:
        outside = exposure_population["population_outside_shakemap_coverage"]
        excluded = exposure_population["excluded_population_estimate"]
        known = exposure_population["population_with_valid_shakemap_exposure"]
        incomplete_coverage = outside > NUMERIC_TOLERANCE or excluded > NUMERIC_TOLERANCE
        coverage_summary = {
            "status": "incomplete" if incomplete_coverage else "complete",
            "total_population_estimate": population_total,
            "population_with_valid_shakemap_exposure": known,
            "population_outside_shakemap_coverage": outside,
            "population_outside_shakemap_coverage_percent": (outside / population_total * 100) if population_total else 0.0,
            "excluded_population_estimate": excluded,
            "county_area_covered_percent": coverage.get("covered_area_percent"),
            "uncovered_or_excluded_population_is_zero": False if incomplete_coverage else None,
            "allocation_scope": "tracts with observed weighted exposure; unknown areas are not assigned an assumed zero risk.",
        }

    warnings = [
        "Severity proportions are synthetic scenario assumptions, not clinically validated earthquake injury distributions.",
        "Arrival buckets are illustrative assumptions and are applied identically across severity categories.",
        "Geographic risk weights are configurable experimental assumptions, not scientifically validated injury probabilities.",
        "Demand is expected fractional patient counts; no individual agents or stochastic sampling are used.",
    ]
    if request.mode == "historical_reference" and calibration_status == "assumption_based_unverified_reference":
        warnings.append("No verified historical demand reference is bundled with this project; this caller-supplied reference is assumption-based, not historically calibrated.")
    if request.mode == "historical_reference" and request.historical_reference and request.historical_reference.verified:
        warnings.append("Historical-reference verification is caller-attested and is not independently checked by this service.")
    if request.mode == "historical_reference" and request.scale_by_relative_exposure:
        warnings.append("Relative weighted-population-exposure scaling between earthquake scenarios is an unvalidated modeling assumption.")
    if incomplete_coverage:
        warnings.append(
            "ShakeMap exposure is incomplete. Population outside valid grid coverage is reported as unknown exposure; the model does not treat it as zero or estimate demand there. Tract allocation is conditional on observed weighted exposure."
        )
    if request.geographic_distribution == "earthquake_exposure_weighted":
        warnings.append("Demand is allocated among tracts in proportion to their valid, observed weighted MMI population exposure.")
    else:
        warnings.append("Population-weighted allocation distributes demand by ACS tract population and does not use a disaster exposure surface.")
    if request.mode == "custom_stress_test":
        warnings.append("Custom patient counts are additional patients seeking healthcare, not total existing hospital occupancy; no care-seeking reduction is applied.")

    event_info = _event_summary(event) if event is not None else None
    registry_scenarios = (scenario_registry or {}).get("supported_scenarios", [])
    if event_info is None and request.event_id:
        registry_match = next((scenario for scenario in registry_scenarios if scenario.get("event_id") == request.event_id), None)
        if registry_match:
            event_info = _event_summary(registry_match)

    return {
        "schema_version": "1.0",
        "scenario_metadata": {
            "scenario_id": f"{request.mode}:{request.event_id or 'population'}",
            "mode": request.mode,
            "calibration_status": calibration_status,
            "demand_basis": demand_basis,
        },
        "mode": request.mode,
        "event": event_info,
        "geographic_distribution": request.geographic_distribution,
        "total_estimated_medical_demand": total_demand,
        "total_estimated_medical_need": medical_need_total,
        "demand_totals_by_severity": severity_totals,
        "demand_totals_by_arrival_bucket": arrival_totals,
        "demand_totals_by_severity_and_arrival": joint_totals,
        "severity_category_order": list(SEVERITY_CATEGORIES),
        "arrival_bucket_order": [
            {
                "bucket_id": bucket.bucket_id,
                "start_hour": bucket.start_hour,
                "end_hour": bucket.end_hour,
                "proportion": bucket.proportion,
            }
            for bucket in request.arrival_distribution
        ],
        "demand_by_tract": tract_outputs,
        "coverage": coverage_summary,
        "parameters_used": {
            "time_horizon_hours": request.time_horizon_hours,
            "intensity_weights": request.intensity_weights if exposure_rows is not None else None,
            "severity_distribution": request.severity_distribution,
            "arrival_distribution": [bucket.model_dump() for bucket in request.arrival_distribution],
            "demand_multiplier": request.demand_multiplier if request.mode == "historical_reference" else None,
            "scale_by_relative_exposure": request.scale_by_relative_exposure,
            "relative_weighted_exposure_ratio": relative_exposure_ratio,
            "target_weighted_population_exposure": weighted_exposure_total,
            "care_seeking_fraction": request.care_seeking_fraction,
        },
        "historical_reference": historical_metadata,
        "assumptions_and_warnings": list(dict.fromkeys(warnings)),
        "conservation": {
            "input_healthcare_demand": total_demand,
            "tract_demand_sum": math.fsum(row["demand_total"] for row in tract_outputs),
            "severity_demand_sum": math.fsum(severity_totals.values()),
            "arrival_demand_sum": math.fsum(arrival_totals.values()),
            "severity_arrival_demand_sum": math.fsum(
                value for by_arrival in joint_totals.values() for value in by_arrival.values()
            ),
        },
    }
