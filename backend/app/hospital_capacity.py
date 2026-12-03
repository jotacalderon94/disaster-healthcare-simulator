"""Deterministic hospital capacity estimates for P0.2.

The model combines HCAI's year-end licensed capacity snapshots with 2025
historical occupancy proxies. Outputs are scenario estimates, not live
operational availability or validated throughput.
"""

from __future__ import annotations

import math
import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.medical_demand import ArrivalBucket, DEFAULT_ARRIVAL_DISTRIBUTION

SCHEMA_VERSION = "1.0"
DEFAULT_TIME_HORIZON_HOURS = 48.0
DEFAULT_ED_TREATMENT_DURATION_HOURS = 4.0
DEFAULT_ACUTE_INPATIENT_LOS_HOURS = 72.0
DEFAULT_CRITICAL_INPATIENT_LOS_HOURS = 120.0
DEFAULT_ED_AVAILABLE_HOURS_PER_DAY = 24.0
TOLERANCE = 1e-8


def _finite_nonnegative(value: float, label: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be finite and nonnegative.")
    return number


class NetworkIntervention(BaseModel):
    """Network defaults applied to every facility unless locally overridden."""

    model_config = ConfigDict(extra="forbid")

    non_icu_gac_capacity_reduction_percent: float = Field(default=0, ge=0, le=100)
    icu_capacity_reduction_percent: float = Field(default=0, ge=0, le=100)
    ed_station_capacity_reduction_percent: float = Field(default=0, ge=0, le=100)
    closed: bool = False
    additional_non_icu_gac_beds: int = Field(default=0, ge=0)
    additional_icu_beds: int = Field(default=0, ge=0)
    additional_ed_treatment_stations: int = Field(default=0, ge=0)

    @field_validator(
        "non_icu_gac_capacity_reduction_percent",
        "icu_capacity_reduction_percent",
        "ed_station_capacity_reduction_percent",
    )
    @classmethod
    def finite_percentages(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Capacity reduction percentages must be finite.")
        return value


class HospitalIntervention(BaseModel):
    """Per-facility overrides; omitted fields inherit network defaults."""

    model_config = ConfigDict(extra="forbid")

    non_icu_gac_capacity_reduction_percent: float | None = Field(default=None, ge=0, le=100)
    icu_capacity_reduction_percent: float | None = Field(default=None, ge=0, le=100)
    ed_station_capacity_reduction_percent: float | None = Field(default=None, ge=0, le=100)
    closed: bool | None = None
    additional_non_icu_gac_beds: int | None = Field(default=None, ge=0)
    additional_icu_beds: int | None = Field(default=None, ge=0)
    additional_ed_treatment_stations: int | None = Field(default=None, ge=0)

    @field_validator(
        "non_icu_gac_capacity_reduction_percent",
        "icu_capacity_reduction_percent",
        "ed_station_capacity_reduction_percent",
    )
    @classmethod
    def finite_optional_percentages(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("Capacity reduction percentages must be finite.")
        return value


class HospitalCapacityRequest(BaseModel):
    """Validated parameters for a deterministic capacity scenario."""

    model_config = ConfigDict(extra="forbid")

    time_horizon_hours: float = Field(default=DEFAULT_TIME_HORIZON_HOURS, gt=0)
    arrival_distribution: list[ArrivalBucket] = Field(
        default_factory=lambda: [ArrivalBucket(**item) for item in DEFAULT_ARRIVAL_DISTRIBUTION],
        min_length=1,
        max_length=24,
    )
    ed_treatment_duration_hours: float = Field(default=DEFAULT_ED_TREATMENT_DURATION_HOURS, gt=0)
    acute_inpatient_los_hours: float = Field(default=DEFAULT_ACUTE_INPATIENT_LOS_HOURS, gt=0)
    critical_inpatient_los_hours: float = Field(default=DEFAULT_CRITICAL_INPATIENT_LOS_HOURS, gt=0)
    ed_available_hours_per_day: float = Field(default=DEFAULT_ED_AVAILABLE_HOURS_PER_DAY, gt=0, le=24)
    network_intervention: NetworkIntervention = Field(default_factory=NetworkIntervention)
    hospital_interventions: dict[str, HospitalIntervention] = Field(default_factory=dict)

    @field_validator(
        "time_horizon_hours",
        "ed_treatment_duration_hours",
        "acute_inpatient_los_hours",
        "critical_inpatient_los_hours",
        "ed_available_hours_per_day",
    )
    @classmethod
    def finite_positive_parameters(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Capacity model parameters must be finite.")
        return value

    @model_validator(mode="after")
    def validate_arrival_buckets(self) -> "HospitalCapacityRequest":
        prior_end = 0.0
        identifiers: set[str] = set()
        for index, bucket in enumerate(self.arrival_distribution):
            if bucket.bucket_id in identifiers:
                raise ValueError("arrival_distribution bucket_id values must be unique.")
            identifiers.add(bucket.bucket_id)
            if not math.isclose(bucket.start_hour, prior_end, rel_tol=0, abs_tol=TOLERANCE):
                raise ValueError("arrival_distribution must be ordered, contiguous, and begin at hour 0.")
            if index and bucket.start_hour < self.arrival_distribution[index - 1].end_hour:
                raise ValueError("arrival_distribution buckets cannot overlap.")
            prior_end = bucket.end_hour
        if not math.isclose(prior_end, self.time_horizon_hours, rel_tol=0, abs_tol=TOLERANCE):
            raise ValueError("arrival_distribution must cover the configured time_horizon_hours.")
        proportion_sum = math.fsum(bucket.proportion for bucket in self.arrival_distribution)
        if not math.isclose(proportion_sum, 1.0, rel_tol=0, abs_tol=TOLERANCE):
            raise ValueError("arrival_distribution proportions must sum to 1.")
        return self


class ArrivalCapacity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket_id: str
    start_hour: float
    end_hour: float
    proportion: float
    theoretical_service_slots: float | None
    estimated_baseline_demand: float | None
    baseline_demand_deficit: float | None
    estimated_additional_service_slots: float | None
    availability_status: Literal["known", "unknown", "ineligible"]


class InpatientResourceCapacity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_status: Literal["known", "unknown", "zero_capacity"]
    capacity_status: Literal["known", "unknown", "zero_capacity"]
    source_licensed_beds: float | None
    licensed_beds_for_resource: float | None
    baseline_historical_occupancy_ratio: float | None
    baseline_estimated_occupied_beds: float | None
    baseline_estimated_available_beds: float | None
    effective_capacity_beds: float | None
    estimated_additional_capacity_beds: float | None
    potentially_displaced_baseline_patients: float | None
    capacity_reduction_percent: float
    surge_beds: int
    data_quality_flags: list[str]


class EmergencyDepartmentCapacity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reported_ed_level: str | None
    receiving_eligibility: Literal["eligible_basic", "eligible_comprehensive", "unverified_standby", "unverified_unreported", "unverified_other"]
    eligible_for_default_emergency_allocation: bool
    source_treatment_stations: float | None
    effective_treatment_stations: float | None
    theoretical_daily_service_slots: float | None
    annual_ed_visits: float | None
    reported_operating_days: int | None
    estimated_baseline_demand_per_day: float | None
    capacity_reduction_percent: float
    surge_stations: int
    closed: bool
    bucket_capacity: list[ArrivalCapacity]
    data_quality_flags: list[str]


class HospitalCapacityRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facility_id: str
    hospital_name: str
    city: str | None
    emergency_department: EmergencyDepartmentCapacity
    source_values: dict[str, Any]
    resources: dict[Literal["non_icu_gac", "icu"], InpatientResourceCapacity]
    baseline_inpatient_occupied_beds: float | None
    baseline_inpatient_available_beds: float | None
    effective_inpatient_capacity_beds: float | None
    estimated_additional_inpatient_capacity_beds: float | None
    potentially_displaced_baseline_patients: float | None
    intervention_applied: dict[str, Any]
    data_quality_flags: list[str]


class CapacityResourceTotal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_capacity_sum_known: float
    baseline_occupied_sum_known: float
    baseline_available_sum_known: float
    effective_capacity_sum_known: float
    estimated_additional_capacity_sum_known: float
    potentially_displaced_sum_known: float
    hospitals_total: int
    capacity_known_hospitals: int
    baseline_availability_known_hospitals: int
    availability_complete: bool


class HospitalCapacityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    scenario_id: str
    parameters_used: dict[str, Any]
    hospital_capacity: list[HospitalCapacityRecord]
    network_totals: dict[str, Any]
    assumptions_and_warnings: list[str]
    provenance: dict[str, Any]


class HospitalCapacityDataError(RuntimeError):
    """Raised when processed HCAI data cannot support a capacity response."""


def _optional_nonnegative_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0:
        return None
    return number


def _optional_integer(value: Any) -> int | None:
    number = _optional_nonnegative_number(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _source_values(properties: dict[str, Any]) -> dict[str, Any]:
    names = (
        "total_licensed_beds",
        "general_acute_care_licensed_beds",
        "medical_surgical_licensed_beds",
        "intensive_care_licensed_beds",
        "burn_care_licensed_beds",
        "general_acute_care_licensed_bed_days",
        "intensive_care_licensed_bed_days",
        "general_acute_care_census_days",
        "intensive_care_census_days",
        "gac_historical_occupancy_proxy",
        "icu_historical_occupancy_proxy",
        "gac_estimated_average_daily_census",
        "icu_estimated_average_daily_census",
        "gac_estimated_average_unoccupied_licensed_beds_proxy",
        "annual_emergency_department_visits",
        "reported_operating_days",
        "emergency_treatment_stations_dec_31",
    )
    return {name: properties.get(name) for name in names}


def _occupancy_estimate(
    *,
    beds: float | None,
    occupancy_ratio: Any,
    bed_days: Any,
    census_days: Any,
    prefix: str,
) -> tuple[float | None, float | None, str, list[str]]:
    flags: list[str] = []
    if beds is None:
        return None, None, "unknown", [f"{prefix}_licensed_beds_missing_or_invalid"]
    if beds == 0:
        bed_day_value = _optional_nonnegative_number(bed_days)
        census_value = _optional_nonnegative_number(census_days)
        if bed_day_value == 0 and census_value == 0:
            return 0.0, 0.0, "zero_capacity", []
        return None, None, "unknown", [f"{prefix}_zero_beds_with_incomplete_or_nonzero_utilization"]
    ratio = _optional_nonnegative_number(occupancy_ratio)
    if ratio is None:
        return None, None, "unknown", [f"{prefix}_occupancy_missing_or_invalid"]
    if ratio > 1:
        return ratio, None, "unknown", [f"{prefix}_occupancy_above_100_percent"]
    bed_day_value = _optional_nonnegative_number(bed_days)
    census_value = _optional_nonnegative_number(census_days)
    if bed_day_value is None or census_value is None:
        return ratio, None, "unknown", [f"{prefix}_utilization_inputs_missing_or_invalid"]
    if bed_day_value == 0:
        return ratio, None, "unknown", [f"{prefix}_zero_licensed_bed_days"]
    return ratio, beds * ratio, "known", flags


def _merge_intervention(
    network: NetworkIntervention,
    local: HospitalIntervention | None,
) -> dict[str, Any]:
    network_values = network.model_dump()
    local_values = local.model_dump(exclude_unset=True) if local else {}
    merged = {**network_values, **local_values}
    # A network closure cannot be undone by a local false value.
    merged["closed"] = bool(network.closed or local_values.get("closed", False))
    return merged


def _effective_capacity(
    source_beds: float | None,
    occupied_beds: float | None,
    reduction_percent: float,
    surge_beds: int,
    *,
    closed: bool,
    resource_status: str,
) -> dict[str, Any]:
    if closed:
        effective = 0.0
    elif source_beds is None:
        effective = None
    else:
        effective = source_beds * (1.0 - reduction_percent / 100.0) + surge_beds
    if occupied_beds is None:
        additional = displaced = None
    elif effective is None:
        additional = displaced = None
    else:
        additional = max(0.0, effective - occupied_beds)
        displaced = max(0.0, occupied_beds - effective)
    if effective == 0 and resource_status == "zero_capacity" and not closed:
        cap_status = "zero_capacity"
    elif effective is None:
        cap_status = "unknown"
    else:
        cap_status = "known"
    return {
        "effective_capacity_beds": effective,
        "estimated_additional_capacity_beds": additional,
        "potentially_displaced_baseline_patients": displaced,
        "capacity_status": cap_status,
    }


def _resource(
    *,
    source_beds: float | None,
    resource_beds: float | None,
    ratio: float | None,
    occupied: float | None,
    status: str,
    flags: list[str],
    reduction_percent: float,
    surge_beds: int,
    closed: bool,
) -> dict[str, Any]:
    if closed and surge_beds > 0:
        flags = [*flags, "surge_ignored_due_to_closure"]
    if occupied is None or resource_beds is None:
        available = None
        resource_status = "unknown"
    elif resource_beds == 0 and occupied == 0:
        available = 0.0
        resource_status = "zero_capacity"
    elif occupied < -TOLERANCE or occupied > resource_beds + TOLERANCE:
        available = None
        resource_status = "unknown"
        flags = [*flags, "derived_occupied_beds_outside_licensed_resource"]
    else:
        available = max(0.0, resource_beds - occupied)
        resource_status = "known"
    effective = _effective_capacity(
        resource_beds,
        occupied,
        reduction_percent,
        surge_beds,
        closed=closed,
        resource_status=resource_status,
    )
    return {
        "resource_status": resource_status if status != "unknown" else "unknown",
        "capacity_status": effective["capacity_status"],
        "source_licensed_beds": source_beds,
        "licensed_beds_for_resource": resource_beds,
        "baseline_historical_occupancy_ratio": ratio,
        "baseline_estimated_occupied_beds": occupied,
        "baseline_estimated_available_beds": available,
        **effective,
        "capacity_reduction_percent": reduction_percent,
        "surge_beds": surge_beds,
        "data_quality_flags": sorted(set(flags)),
    }


def _ed_level(properties: dict[str, Any]) -> tuple[str, bool]:
    level = properties.get("emergency_department_level_dec_31")
    if level == "Basic":
        return "eligible_basic", True
    if level == "Comprehensive":
        return "eligible_comprehensive", True
    if level == "Standby":
        return "unverified_standby", False
    if level is None:
        return "unverified_unreported", False
    return "unverified_other", False


def _ed_capacity(
    properties: dict[str, Any],
    intervention: dict[str, Any],
    request: HospitalCapacityRequest,
) -> dict[str, Any]:
    flags: list[str] = []
    status, eligible = _ed_level(properties)
    source_stations = _optional_nonnegative_number(properties.get("emergency_treatment_stations_dec_31"))
    visits = _optional_nonnegative_number(properties.get("annual_emergency_department_visits"))
    operating_days = _optional_integer(properties.get("reported_operating_days"))
    annual_source = properties.get("annual_emergency_department_visits")
    stations_source = properties.get("emergency_treatment_stations_dec_31")
    if stations_source is not None and source_stations is None:
        flags.append("ed_treatment_stations_invalid")
    if annual_source is not None and visits is None:
        flags.append("annual_ed_visits_invalid")
    if properties.get("reported_operating_days") is not None and (operating_days is None or operating_days == 0):
        flags.append("reported_operating_days_invalid_or_zero")
    if intervention["closed"]:
        effective_stations = 0.0
    elif source_stations is None:
        effective_stations = None
        flags.append("ed_treatment_stations_missing")
    else:
        effective_stations = (
            source_stations * (1.0 - intervention["ed_station_capacity_reduction_percent"] / 100.0)
            + intervention["additional_ed_treatment_stations"]
        )
    if visits is not None and operating_days is not None and operating_days > 0:
        baseline_daily = visits / operating_days
    else:
        baseline_daily = None
    if baseline_daily is None:
        flags.append("baseline_ed_demand_unknown")

    daily_slots = (
        effective_stations * request.ed_available_hours_per_day / request.ed_treatment_duration_hours
        if effective_stations is not None
        else None
    )
    bucket_capacity: list[dict[str, Any]] = []
    for bucket in request.arrival_distribution:
        duration = bucket.end_hour - bucket.start_hour
        available_hours = duration * request.ed_available_hours_per_day / 24.0
        theoretical = (
            effective_stations * available_hours / request.ed_treatment_duration_hours
            if effective_stations is not None
            else None
        )
        baseline = baseline_daily * available_hours / request.ed_available_hours_per_day if baseline_daily is not None else None
        deficit = max(0.0, baseline - theoretical) if baseline is not None and theoretical is not None else None
        if intervention["closed"] or not eligible:
            additional = 0.0
            availability_status = "ineligible"
        elif theoretical is None or baseline is None:
            additional = None
            availability_status = "unknown"
        else:
            additional = max(0.0, theoretical - baseline)
            availability_status = "known"
        bucket_capacity.append({
            "bucket_id": bucket.bucket_id,
            "start_hour": bucket.start_hour,
            "end_hour": bucket.end_hour,
            "proportion": bucket.proportion,
            "theoretical_service_slots": theoretical,
            "estimated_baseline_demand": baseline,
            "baseline_demand_deficit": deficit,
            "estimated_additional_service_slots": additional,
            "availability_status": availability_status,
        })
    if not eligible:
        flags.append("ed_receiving_not_verified_for_default_emergency_allocation")
    if intervention["closed"]:
        flags.append("hospital_closed_no_new_emergency_capacity")
        if intervention["additional_ed_treatment_stations"] > 0:
            flags.append("surge_ignored_due_to_closure")
    return {
        "reported_ed_level": properties.get("emergency_department_level_dec_31"),
        "receiving_eligibility": status,
        "eligible_for_default_emergency_allocation": eligible and not intervention["closed"],
        "source_treatment_stations": source_stations,
        "effective_treatment_stations": effective_stations,
        "theoretical_daily_service_slots": daily_slots,
        "annual_ed_visits": visits,
        "reported_operating_days": operating_days,
        "estimated_baseline_demand_per_day": baseline_daily,
        "capacity_reduction_percent": intervention["ed_station_capacity_reduction_percent"],
        "surge_stations": intervention["additional_ed_treatment_stations"],
        "closed": intervention["closed"],
        "bucket_capacity": bucket_capacity,
        "data_quality_flags": sorted(set(flags)),
    }


def _sum_known(records: list[dict[str, Any]], key: str) -> tuple[float, int]:
    values = [record[key] for record in records if record.get(key) is not None]
    return math.fsum(values), len(values)


def _network_totals(records: list[dict[str, Any]], request: HospitalCapacityRequest) -> dict[str, Any]:
    totals: dict[str, Any] = {"hospital_count": len(records)}
    for resource_key, display in (("non_icu_gac", "non_icu_gac"), ("icu", "icu")):
        items = [record["resources"][resource_key] for record in records]
        fields = {
            "source_capacity_sum_known": "licensed_beds_for_resource",
            "baseline_occupied_sum_known": "baseline_estimated_occupied_beds",
            "baseline_available_sum_known": "baseline_estimated_available_beds",
            "effective_capacity_sum_known": "effective_capacity_beds",
            "estimated_additional_capacity_sum_known": "estimated_additional_capacity_beds",
            "potentially_displaced_sum_known": "potentially_displaced_baseline_patients",
        }
        values = {name: _sum_known(items, key) for name, key in fields.items()}
        availability_count = values["baseline_available_sum_known"][1]
        capacity_count = values["effective_capacity_sum_known"][1]
        totals[display] = {
            **{name: count_value[0] for name, count_value in values.items()},
            "hospitals_total": len(records),
            "capacity_known_hospitals": capacity_count,
            "baseline_availability_known_hospitals": availability_count,
            "availability_complete": availability_count == len(records),
        }
    ed_records = [record["emergency_department"] for record in records]
    totals["emergency_department"] = {
        "eligible_hospital_count": sum(record["eligible_for_default_emergency_allocation"] for record in ed_records),
        "treatment_stations_sum_known": math.fsum(record["effective_treatment_stations"] or 0 for record in ed_records),
        "treatment_station_reporting_hospitals": sum(record["effective_treatment_stations"] is not None for record in ed_records),
        "treatment_station_unknown_hospitals": sum(record["effective_treatment_stations"] is None for record in ed_records),
        "bucket_capacity": [],
    }
    for bucket in request.arrival_distribution:
        rows = [next(row for row in record["bucket_capacity"] if row["bucket_id"] == bucket.bucket_id) for record in ed_records]
        totals["emergency_department"]["bucket_capacity"].append({
            "bucket_id": bucket.bucket_id,
            "theoretical_service_slots_sum_known": math.fsum(row["theoretical_service_slots"] or 0 for row in rows),
            "additional_service_slots_sum_known": math.fsum(row["estimated_additional_service_slots"] or 0 for row in rows),
            "baseline_demand_deficit_sum_known": math.fsum(row["baseline_demand_deficit"] or 0 for row in rows),
            "theoretical_capacity_known_hospitals": sum(row["theoretical_service_slots"] is not None for row in rows),
            "baseline_demand_known_hospitals": sum(row["estimated_baseline_demand"] is not None for row in rows),
            "additional_capacity_known_hospitals": sum(row["availability_status"] == "known" for row in rows),
        })
    return totals


def calculate_hospital_capacity(
    request: HospitalCapacityRequest,
    hospital_geojson: dict[str, Any],
) -> dict[str, Any]:
    """Calculate per-hospital baseline and scenario capacity estimates."""
    features = hospital_geojson.get("features")
    if not isinstance(features, list):
        raise HospitalCapacityDataError("Processed hospital GeoJSON has no feature list.")
    hospitals: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for feature in features:
        properties = feature.get("properties") if isinstance(feature, dict) else None
        if not isinstance(properties, dict):
            raise HospitalCapacityDataError("Processed hospital GeoJSON contains an invalid feature.")
        facility_id = properties.get("facility_id")
        if not isinstance(facility_id, str) or not facility_id:
            raise HospitalCapacityDataError("Processed hospital GeoJSON contains a facility without an ID.")
        if facility_id in seen_ids:
            raise HospitalCapacityDataError(f"Processed hospital GeoJSON repeats facility ID {facility_id}.")
        seen_ids.add(facility_id)
        hospitals.append(properties)
    unknown_ids = sorted(set(request.hospital_interventions) - seen_ids)
    if unknown_ids:
        raise ValueError(f"Unknown HCAI facility_id: {unknown_ids[0]}")

    records: list[dict[str, Any]] = []
    for properties in hospitals:
        fid = properties["facility_id"]
        intervention = _merge_intervention(request.network_intervention, request.hospital_interventions.get(fid))
        flags: list[str] = []
        gac_beds = _optional_nonnegative_number(properties.get("general_acute_care_licensed_beds"))
        icu_beds = _optional_nonnegative_number(properties.get("intensive_care_licensed_beds"))
        gac_ratio, gac_occupied, gac_status, gac_flags = _occupancy_estimate(
            beds=gac_beds,
            occupancy_ratio=properties.get("gac_historical_occupancy_proxy"),
            bed_days=properties.get("general_acute_care_licensed_bed_days"),
            census_days=properties.get("general_acute_care_census_days"),
            prefix="gac",
        )
        icu_ratio, icu_occupied, icu_status, icu_flags = _occupancy_estimate(
            beds=icu_beds,
            occupancy_ratio=properties.get("icu_historical_occupancy_proxy"),
            bed_days=properties.get("intensive_care_licensed_bed_days"),
            census_days=properties.get("intensive_care_census_days"),
            prefix="icu",
        )
        flags.extend(gac_flags)
        flags.extend(icu_flags)
        if gac_beds is None or icu_beds is None:
            non_icu_beds = None
            non_icu_occupied = None
            non_icu_ratio = None
            non_icu_status = "unknown"
            non_icu_flags = ["non_icu_gac_source_beds_missing_or_invalid"]
        else:
            non_icu_beds = gac_beds - icu_beds
            if non_icu_beds < -TOLERANCE:
                non_icu_beds = None
                non_icu_occupied = None
                non_icu_ratio = None
                non_icu_status = "unknown"
                non_icu_flags = ["icu_licensed_beds_exceed_gac_subtotal"]
            elif gac_occupied is None or icu_occupied is None:
                non_icu_beds = max(0.0, non_icu_beds)
                non_icu_occupied = None
                non_icu_ratio = None
                non_icu_status = "unknown"
                non_icu_flags = ["non_icu_occupancy_requires_valid_gac_and_icu_estimates"]
            else:
                non_icu_beds = max(0.0, non_icu_beds)
                non_icu_occupied = gac_occupied - icu_occupied
                if non_icu_occupied < -TOLERANCE or non_icu_occupied > non_icu_beds + TOLERANCE:
                    non_icu_occupied = None
                    non_icu_ratio = None
                    non_icu_status = "unknown"
                    non_icu_flags = ["derived_non_icu_occupancy_inconsistent_with_gac_minus_icu"]
                else:
                    non_icu_occupied = max(0.0, non_icu_occupied)
                    non_icu_ratio = non_icu_occupied / non_icu_beds if non_icu_beds > 0 else 0.0
                    non_icu_status = "zero_capacity" if non_icu_beds == 0 else "known"
                    non_icu_flags = []

        non_icu = _resource(
            source_beds=gac_beds,
            resource_beds=non_icu_beds,
            ratio=non_icu_ratio,
            occupied=non_icu_occupied,
            status=non_icu_status,
            flags=non_icu_flags,
            reduction_percent=intervention["non_icu_gac_capacity_reduction_percent"],
            surge_beds=intervention["additional_non_icu_gac_beds"],
            closed=intervention["closed"],
        )
        icu = _resource(
            source_beds=icu_beds,
            resource_beds=icu_beds,
            ratio=icu_ratio,
            occupied=icu_occupied,
            status=icu_status,
            flags=icu_flags,
            reduction_percent=intervention["icu_capacity_reduction_percent"],
            surge_beds=intervention["additional_icu_beds"],
            closed=intervention["closed"],
        )
        # A resource with a valid licensed count but invalid occupancy still has
        # known effective licensed capacity; baseline availability stays unknown.
        total_occ = None if non_icu_occupied is None or icu_occupied is None else non_icu_occupied + icu_occupied
        total_base = None if non_icu_beds is None or icu_beds is None else non_icu_beds + icu_beds
        total_effective = (
            None
            if non_icu["effective_capacity_beds"] is None or icu["effective_capacity_beds"] is None
            else non_icu["effective_capacity_beds"] + icu["effective_capacity_beds"]
        )
        total_additional = (
            None
            if total_effective is None or total_occ is None
            else max(0.0, total_effective - total_occ)
        )
        total_displaced = (
            None
            if total_effective is None or total_occ is None
            else max(0.0, total_occ - total_effective)
        )
        baseline_available = (
            None if total_base is None or total_occ is None else max(0.0, total_base - total_occ)
        )
        ed = _ed_capacity(properties, intervention, request)
        flags.extend(non_icu["data_quality_flags"])
        flags.extend(icu["data_quality_flags"])
        records.append({
            "facility_id": fid,
            "hospital_name": str(properties.get("hospital_name") or "Unknown hospital"),
            "city": properties.get("city"),
            "emergency_department": ed,
            "source_values": _source_values(properties),
            "resources": {"non_icu_gac": non_icu, "icu": icu},
            "baseline_inpatient_occupied_beds": total_occ,
            "baseline_inpatient_available_beds": baseline_available,
            "effective_inpatient_capacity_beds": total_effective,
            "estimated_additional_inpatient_capacity_beds": total_additional,
            "potentially_displaced_baseline_patients": total_displaced,
            "intervention_applied": intervention,
            "data_quality_flags": sorted(set(flags + ed["data_quality_flags"])),
        })

    network_totals = _network_totals(records, request)
    scenario_parameters = request.model_dump(mode="json")
    scenario_fingerprint = hashlib.sha256(
        json.dumps(scenario_parameters, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:12]
    return {
        "schema_version": SCHEMA_VERSION,
        "scenario_id": f"hospital-capacity:v1:{scenario_fingerprint}",
        "parameters_used": {
            "time_horizon_hours": request.time_horizon_hours,
            "arrival_distribution": [bucket.model_dump() for bucket in request.arrival_distribution],
            "ed_treatment_duration_hours": request.ed_treatment_duration_hours,
            "acute_inpatient_los_hours": request.acute_inpatient_los_hours,
            "critical_inpatient_los_hours": request.critical_inpatient_los_hours,
            "ed_available_hours_per_day": request.ed_available_hours_per_day,
            "network_intervention": request.network_intervention.model_dump(),
            "hospital_interventions": {
                key: value.model_dump(exclude_unset=True)
                for key, value in request.hospital_interventions.items()
            },
            "inpatient_arrival_and_discharge_policy": (
                "No patient schedule is generated. P0.3 applies admission times from assigned demand and these LOS assumptions."
            ),
        },
        "hospital_capacity": records,
        "network_totals": network_totals,
        "assumptions_and_warnings": [
            "HCAI licensed beds and utilization describe 2025 reporting, not current operational availability.",
            "Baseline occupied beds estimate = year-end licensed beds multiplied by the valid 2025 historical occupancy proxy.",
            "HCAI defines GAC subtotal as the sum of GAC bed designations, including ICU. Non-ICU GAC is derived as GAC minus ICU.",
            "ED treatment stations are concurrent-position proxies; throughput uses the configured treatment duration and is theoretical, not validated operating capacity.",
            "ED availability assumes the configured open hours are distributed uniformly across each day; annual historical visits are also spread uniformly over reported operating days.",
            "Basic and Comprehensive ED levels are eligible by conservative MVP policy; Standby and unreported levels are unverified and excluded from default emergency allocation.",
            "ED duration and inpatient length-of-stay defaults are illustrative and are not clinically validated.",
            "Network intervention fields apply to every hospital. Explicit per-hospital scalar fields override network values; closures combine by OR and cannot be reopened locally.",
            "Capacity reductions affect resources only, not baseline occupancy. Surge is applied after reduction. Closed hospitals have zero effective capacity and cannot receive new patients; their surge is ignored.",
            "Potentially displaced baseline patients are reported separately and are not added to P0.1 medical demand.",
            "No earthquake MMI damage probability, CMS staffing-to-bed conversion, patient allocation, routing, or optimization is applied.",
        ],
        "provenance": {
            "hospital_layer": "data/processed/la_county_hospitals_2025.geojson",
            "source": "HCAI Final 2025 Hospital Annual Utilization Database",
            "source_extract_date": "2026-10-01",
            "source_reporting_period": "2025 calendar year or reported operating period",
            "model": "P0.2 deterministic hospital capacity estimates",
        },
    }
