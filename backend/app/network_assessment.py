"""Combined demand and estimated capacity assessment (P0.5).

This module composes the existing P0.1 and P0.2 calculations. It does not
allocate patients to facilities or predict queues, admission, or outcomes.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.hospital_capacity import (
    HospitalCapacityRequest,
    _merge_intervention,
    calculate_hospital_capacity,
)
from app.medical_demand import (
    MedicalDemandRequest,
    calculate_medical_demand,
)


class NetworkAssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    demand: MedicalDemandRequest
    baseline: HospitalCapacityRequest = Field(default_factory=HospitalCapacityRequest)
    disrupted: HospitalCapacityRequest
    mitigated: HospitalCapacityRequest
    acute_inpatient_ed_fraction: float = Field(default=1.0, ge=0, le=1)
    critical_inpatient_ed_fraction: float = Field(default=1.0, ge=0, le=1)

    @field_validator("acute_inpatient_ed_fraction", "critical_inpatient_ed_fraction")
    @classmethod
    def fractions_are_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("ED fractions must be finite.")
        return value

    @model_validator(mode="after")
    def validate_scenario_contract(self) -> "NetworkAssessmentRequest":
        demand_buckets = [
            (b.bucket_id, b.start_hour, b.end_hour, b.proportion)
            for b in self.demand.arrival_distribution
        ]
        for name, scenario in (("baseline", self.baseline), ("disrupted", self.disrupted), ("mitigated", self.mitigated)):
            capacity_buckets = [
                (b.bucket_id, b.start_hour, b.end_hour, b.proportion)
                for b in scenario.arrival_distribution
            ]
            if scenario.time_horizon_hours != self.demand.time_horizon_hours or capacity_buckets != demand_buckets:
                raise ValueError(f"{name} capacity arrival buckets must exactly match medical demand buckets and horizon.")
            if (
                scenario.ed_treatment_duration_hours != self.disrupted.ed_treatment_duration_hours
                or scenario.acute_inpatient_los_hours != self.disrupted.acute_inpatient_los_hours
                or scenario.critical_inpatient_los_hours != self.disrupted.critical_inpatient_los_hours
                or scenario.ed_available_hours_per_day != self.disrupted.ed_available_hours_per_day
            ):
                raise ValueError("ED duration, inpatient LOS, and ED operating hours must be identical in all scenarios.")
        if not self._is_unmodified(self.baseline):
            raise ValueError("Baseline capacity scenario must not contain disruptions or additional resources.")
        self._validate_mitigation_retains_disruption()
        return self

    @staticmethod
    def _is_unmodified(scenario: HospitalCapacityRequest) -> bool:
        net = scenario.network_intervention
        if net.closed or any(getattr(net, field) != 0 for field in (
            "non_icu_gac_capacity_reduction_percent", "icu_capacity_reduction_percent",
            "ed_station_capacity_reduction_percent", "additional_non_icu_gac_beds",
            "additional_icu_beds", "additional_ed_treatment_stations",
        )):
            return False
        return all(not intervention.model_dump(exclude_unset=True) for intervention in scenario.hospital_interventions.values())

    def _validate_mitigation_retains_disruption(self) -> None:
        net_fields = (
            "non_icu_gac_capacity_reduction_percent", "icu_capacity_reduction_percent",
            "ed_station_capacity_reduction_percent", "additional_non_icu_gac_beds",
            "additional_icu_beds", "additional_ed_treatment_stations",
        )
        disrupted_net = self.disrupted.network_intervention
        mitigated_net = self.mitigated.network_intervention
        if mitigated_net.closed != disrupted_net.closed:
            raise ValueError("Mitigation must retain disrupted network closure settings.")
        for reduction in net_fields[:3]:
            if getattr(mitigated_net, reduction) != getattr(disrupted_net, reduction):
                raise ValueError("Mitigation must retain disrupted network capacity reductions.")
        for addition in net_fields[3:]:
            if getattr(mitigated_net, addition) < getattr(disrupted_net, addition):
                raise ValueError("Mitigation may not remove resources present in the disrupted scenario.")
        for facility_id in set(self.disrupted.hospital_interventions) | set(self.mitigated.hospital_interventions):
            d = _merge_intervention(disrupted_net, self.disrupted.hospital_interventions.get(facility_id))
            m = _merge_intervention(mitigated_net, self.mitigated.hospital_interventions.get(facility_id))
            for key in net_fields[:3] + ("closed",):
                if d[key] != m[key]:
                    raise ValueError("Mitigation must retain each hospital's disrupted reductions and closure settings.")
            for key in net_fields[3:]:
                if m[key] < d[key]:
                    raise ValueError("Mitigation may not remove hospital resources present in the disrupted scenario.")


class NetworkAssessmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"]
    demand: dict[str, Any]
    scenarios: dict[str, Any]
    mitigation_changes_vs_disrupted: dict[str, Any]
    resource_requirements: dict[str, Any]
    assumptions_and_limitations: list[str]
    source_provenance: dict[str, Any]


def _number(value: float | None) -> float | None:
    if value is None:
        return None
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Assessment produced a non-finite value.")
    return result


def _occupancy_at(arrivals: list[float], buckets: list[Any], los: float, time: float) -> float:
    total = 0.0
    for count, bucket in zip(arrivals, buckets):
        duration = bucket.end_hour - bucket.start_hour
        overlap = max(0.0, min(bucket.end_hour, time) - max(bucket.start_hour, time - los))
        total += count * overlap / duration
    return total


def _bed_time_series(
    arrivals: list[float], buckets: list[Any], los: float, horizon: float,
) -> list[dict[str, float]]:
    breakpoints = {0.0, horizon}
    for bucket in buckets:
        for point in (bucket.start_hour, bucket.end_hour, bucket.start_hour + los, bucket.end_hour + los):
            if 0 <= point <= horizon:
                breakpoints.add(point)
    ordered = sorted(breakpoints)
    result = []
    for bucket in buckets:
        candidates = [bucket.start_hour, bucket.end_hour]
        candidates.extend(t for t in ordered if bucket.start_hour <= t <= bucket.end_hour)
        values = [_occupancy_at(arrivals, buckets, los, t) for t in candidates]
        result.append({
            "bucket_id": bucket.bucket_id,
            "start_hour": bucket.start_hour,
            "end_hour": bucket.end_hour,
            "requirement_at_start": _occupancy_at(arrivals, buckets, los, bucket.start_hour),
            "requirement_at_end": _occupancy_at(arrivals, buckets, los, bucket.end_hour),
            "peak_requirement": max(values, default=0.0),
        })
    return result


def _resource_assessment(
    capacity: dict[str, Any], demand: dict[str, Any], request: NetworkAssessmentRequest,
) -> dict[str, Any]:
    buckets = request.demand.arrival_distribution
    severity = demand["demand_totals_by_severity_and_arrival"]
    ed_requirements = []
    for i, bucket in enumerate(buckets):
        ed_only = severity["ed_only"][bucket.bucket_id]
        acute = severity["acute_inpatient"][bucket.bucket_id] * request.acute_inpatient_ed_fraction
        critical = severity["critical_inpatient"][bucket.bucket_id] * request.critical_inpatient_ed_fraction
        required = ed_only + acute + critical
        cap_rows = [
            hospital["emergency_department"]["bucket_capacity"][i]
            for hospital in capacity["hospital_capacity"]
        ]
        known_rows = [
            row for row, hospital in zip(cap_rows, capacity["hospital_capacity"])
            if row["availability_status"] == "known" or hospital["emergency_department"]["closed"]
        ]
        excluded = sum(
            row["availability_status"] == "ineligible" and not hospital["emergency_department"]["closed"]
            for row, hospital in zip(cap_rows, capacity["hospital_capacity"])
        )
        unknown = len(cap_rows) - len(known_rows) - excluded
        available = math.fsum(row["estimated_additional_service_slots"] or 0.0 for row in known_rows)
        known = len(known_rows)
        total = capacity["network_totals"]["hospital_count"]
        ed_requirements.append({
            "bucket_id": bucket.bucket_id,
            "start_hour": bucket.start_hour,
            "end_hour": bucket.end_hour,
            "additional_ed_treatment_requirements": _number(required),
            "estimated_additional_ed_treatment_slots": _number(available) if known else None,
            "potential_slot_shortfall": _number(max(0.0, required - available)) if known else None,
            "resource_pressure_ratio": _number(required / available) if available > 0 else None,
            "known_capacity_hospitals": known,
            "excluded_by_receiving_policy_hospitals": excluded,
            "unknown_capacity_hospitals": unknown,
            "total_hospitals": total,
            "coverage_status": "complete" if unknown == 0 and excluded == 0 else "complete_with_policy_exclusions" if unknown == 0 else "partial" if known else "unknown",
        })

    bed_results = {}
    for resource, severity_key, los in (
        ("non_icu_gac", "acute_inpatient", request.disrupted.acute_inpatient_los_hours),
        ("icu", "critical_inpatient", request.disrupted.critical_inpatient_los_hours),
    ):
        arrivals = [severity[severity_key][bucket.bucket_id] for bucket in buckets]
        series = _bed_time_series(arrivals, buckets, los, request.demand.time_horizon_hours)
        total_hospitals = capacity["network_totals"][resource]["hospitals_total"]
        available = 0.0
        # Capacity interventions change how much of the pre-existing occupied load
        # can be accommodated; they do not turn displaced baseline patients into demand.
        used = 0
        for record in capacity["hospital_capacity"]:
            item = record["resources"][resource]
            if item["baseline_estimated_occupied_beds"] is None or item["effective_capacity_beds"] is None:
                continue
            available += max(0.0, item["effective_capacity_beds"] - item["baseline_estimated_occupied_beds"])
            used += 1
        # Scenario-specific post-intervention capacity remaining after the same
        # historical occupied-bed estimate; this is a modeled resource estimate.
        known = used
        peak = max((row["peak_requirement"] for row in series), default=0.0)
        for row in series:
            row["potential_shortfall_at_bucket_peak"] = _number(max(0.0, row["peak_requirement"] - available)) if known else None
            row["resource_pressure_ratio_at_bucket_peak"] = _number(row["peak_requirement"] / available) if available > 0 else None
        bed_results[resource] = {
            "length_of_stay_hours": los,
            "concurrent_additional_bed_requirements_by_time_bucket": series,
            "peak_additional_bed_requirement": _number(peak),
            "estimated_available_beds": _number(available) if known else None,
            "potential_bed_shortfall_at_peak": _number(max(0.0, peak - available)) if known else None,
            "resource_pressure_ratio_at_peak": _number(peak / available) if available > 0 else None,
            "known_capacity_hospitals": known,
            "total_hospitals": total_hospitals,
            "coverage_status": "complete" if known == total_hospitals else "partial" if known else "unknown",
        }
    return {"emergency_department": {"by_arrival_bucket": ed_requirements}, "inpatient": bed_results}


def _add_capacity_per_hospital(
    scenario: HospitalCapacityRequest, field: str, amount: int,
) -> HospitalCapacityRequest:
    """Add candidate resources using the existing network/per-hospital semantics."""
    network = scenario.network_intervention.model_dump()
    network[field] += amount
    local = {}
    for facility_id, intervention in scenario.hospital_interventions.items():
        values = intervention.model_dump(exclude_unset=True)
        if field in values:
            values[field] += amount
        local[facility_id] = type(intervention)(**values)
    return scenario.model_copy(update={
        "network_intervention": type(scenario.network_intervention)(**network),
        "hospital_interventions": local,
    })


def _minimum_verified_addition(
    request: NetworkAssessmentRequest,
    demand: dict[str, Any],
    hospital_geojson: dict[str, Any],
    scenario_name: str,
    resource: str,
) -> int | None:
    """Find a per-hospital integer addition that resolves known modeled gaps."""
    scenario = getattr(request, scenario_name)
    initial_capacity = calculate_hospital_capacity(scenario, hospital_geojson)
    initial_assessment = _resource_assessment(initial_capacity, demand, request)

    if resource == "additional_ed_treatment_stations":
        initial_ed_rows = initial_assessment["emergency_department"]["by_arrival_bucket"]
        if initial_ed_rows and all(
            row["potential_slot_shortfall"] is not None and row["potential_slot_shortfall"] <= 1e-9
            for row in initial_ed_rows
        ):
            return 0
        can_receive = any(
            not item["emergency_department"]["closed"]
            and item["emergency_department"]["eligible_for_default_emergency_allocation"]
            and item["emergency_department"]["source_treatment_stations"] is not None
            and item["emergency_department"]["estimated_baseline_demand_per_day"] is not None
            for item in initial_capacity["hospital_capacity"]
        )
    else:
        key = "non_icu_gac" if resource == "additional_non_icu_gac_beds" else "icu"
        initial_gap = initial_assessment["inpatient"][key]["potential_bed_shortfall_at_peak"]
        if initial_gap is not None and initial_gap <= 1e-9:
            return 0
        can_receive = any(
            not item["intervention_applied"]["closed"]
            and item["resources"][key]["baseline_estimated_occupied_beds"] is not None
            and item["resources"][key]["effective_capacity_beds"] is not None
            for item in initial_capacity["hospital_capacity"]
        )
    if not can_receive:
        return None

    def resolved(amount: int) -> bool:
        if amount == 0:
            assessment = initial_assessment
        else:
            candidate = _add_capacity_per_hospital(scenario, resource, amount)
            capacity = calculate_hospital_capacity(candidate, hospital_geojson)
            assessment = _resource_assessment(capacity, demand, request)
        if resource == "additional_ed_treatment_stations":
            rows = assessment["emergency_department"]["by_arrival_bucket"]
            return bool(rows) and all(
                row["potential_slot_shortfall"] is not None and row["potential_slot_shortfall"] <= 1e-9
                for row in rows
            )
        key = "non_icu_gac" if resource == "additional_non_icu_gac_beds" else "icu"
        shortfall = assessment["inpatient"][key]["potential_bed_shortfall_at_peak"]
        return shortfall is not None and shortfall <= 1e-9

    if resolved(0):
        return 0
    high = 1
    while high < 1_000_000 and not resolved(high):
        high *= 2
    if high >= 1_000_000 and not resolved(high):
        return None
    low = 0
    while low + 1 < high:
        middle = (low + high) // 2
        if resolved(middle):
            high = middle
        else:
            low = middle
    return high


def _resource_requirements(
    request: NetworkAssessmentRequest,
    demand: dict[str, Any],
    hospital_geojson: dict[str, Any],
    assessments: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    requirements: dict[str, Any] = {}
    for scenario_name in ("disrupted", "mitigated"):
        assessment = assessments[scenario_name]
        ed_rows = assessment["emergency_department"]["by_arrival_bucket"]
        known_gaps = [row for row in ed_rows if row["potential_slot_shortfall"] is not None]
        peak_ed = max(known_gaps, key=lambda row: row["potential_slot_shortfall"], default=None)
        duration = request.disrupted.ed_treatment_duration_hours
        interval_hours = (peak_ed["end_hour"] - peak_ed["start_hour"]) if peak_ed else None
        slots = peak_ed["potential_slot_shortfall"] if peak_ed else None
        ed_unknown = any(row["potential_slot_shortfall"] is None for row in ed_rows)
        ed = {
            "additional_treatment_slots": _number(slots),
            "critical_interval": peak_ed["bucket_id"] if peak_ed else None,
            "theoretical_station_lower_bound": math.ceil(
                slots * duration / (interval_hours * request.disrupted.ed_available_hours_per_day / 24.0)
            ) if slots is not None and interval_hours and slots > 0 else 0 if slots == 0 else None,
            "model_verified_additional_stations_per_hospital": _minimum_verified_addition(
                request, demand, hospital_geojson, scenario_name, "additional_ed_treatment_stations"
            ) if slots is not None else None,
            "validation_scope": "known eligible hospitals; unknown or policy-excluded ED capacity remains outside this estimate",
            "has_unknown_or_excluded_capacity": ed_unknown or any(row["excluded_by_receiving_policy_hospitals"] for row in ed_rows),
        }
        beds: dict[str, Any] = {}
        for key, field in (("non_icu_gac", "additional_non_icu_gac_beds"), ("icu", "additional_icu_beds")):
            resource = assessment["inpatient"][key]
            gap = resource["potential_bed_shortfall_at_peak"]
            beds[key] = {
                "peak_concurrent_shortfall_beds": _number(gap),
                "additional_beds_lower_bound": math.ceil(gap) if gap is not None else None,
                "model_verified_additional_beds_per_hospital": _minimum_verified_addition(
                    request, demand, hospital_geojson, scenario_name, field
                ) if gap is not None else None,
                "validation_scope": f"{resource['known_capacity_hospitals']} of {resource['total_hospitals']} hospitals with known occupied-bed and effective-capacity inputs",
                "has_unknown_capacity": resource["known_capacity_hospitals"] < resource["total_hospitals"],
            }
        requirements[scenario_name] = {"emergency_department": ed, "inpatient": beds}
    return requirements


def calculate_network_assessment(
    request: NetworkAssessmentRequest,
    population_geojson: dict[str, Any],
    exposure_artifacts: dict[str, dict[str, Any]],
    hospital_geojson: dict[str, Any],
    *,
    scenario_registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose existing demand/capacity engines and compare three scenarios."""
    demand = calculate_medical_demand(request.demand, population_geojson, exposure_artifacts, scenario_registry=scenario_registry)
    capacities = {
        name: calculate_hospital_capacity(getattr(request, name), hospital_geojson)
        for name in ("baseline", "disrupted", "mitigated")
    }
    assessments = {name: _resource_assessment(value, demand, request) for name, value in capacities.items()}
    requirements = _resource_requirements(request, demand, hospital_geojson, assessments)
    comparison: dict[str, Any] = {"scenarios": {}}
    for name in capacities:
        comparison["scenarios"][name] = {
            **assessments[name],
            "estimated_available_resources": {
                "non_icu_gac_beds": assessments[name]["inpatient"]["non_icu_gac"]["estimated_available_beds"],
                "icu_beds": assessments[name]["inpatient"]["icu"]["estimated_available_beds"],
                "ed_slots_by_bucket": [row["estimated_additional_ed_treatment_slots"] for row in assessments[name]["emergency_department"]["by_arrival_bucket"]],
            },
            "potential_shortfalls": {
                "non_icu_gac_beds_at_peak": assessments[name]["inpatient"]["non_icu_gac"]["potential_bed_shortfall_at_peak"],
                "icu_beds_at_peak": assessments[name]["inpatient"]["icu"]["potential_bed_shortfall_at_peak"],
                "ed_slots_by_bucket": [row["potential_slot_shortfall"] for row in assessments[name]["emergency_department"]["by_arrival_bucket"]],
            },
            "capacity_scenario_id": capacities[name]["scenario_id"],
        }
    changes = {}
    for resource in ("non_icu_gac", "icu"):
        baseline = comparison["scenarios"]["baseline"]["inpatient"][resource]
        d = comparison["scenarios"]["disrupted"]["inpatient"][resource]
        m = comparison["scenarios"]["mitigated"]["inpatient"][resource]
        valid = d["known_capacity_hospitals"] == m["known_capacity_hospitals"]
        baseline_valid = baseline["known_capacity_hospitals"] == d["known_capacity_hospitals"]
        changes[resource] = {
            "available_bed_change_disrupted_vs_baseline": _number(d["estimated_available_beds"] - baseline["estimated_available_beds"]) if baseline_valid and baseline["estimated_available_beds"] is not None and d["estimated_available_beds"] is not None else None,
            "potential_shortfall_change_disrupted_vs_baseline": _number(d["potential_bed_shortfall_at_peak"] - baseline["potential_bed_shortfall_at_peak"]) if baseline_valid and baseline["potential_bed_shortfall_at_peak"] is not None and d["potential_bed_shortfall_at_peak"] is not None else None,
            "baseline_comparison_valid": baseline_valid,
            "available_bed_change_mitigated_vs_disrupted": _number(m["estimated_available_beds"] - d["estimated_available_beds"]) if valid and d["estimated_available_beds"] is not None and m["estimated_available_beds"] is not None else None,
            "potential_shortfall_reduction_mitigated_vs_disrupted": _number(d["potential_bed_shortfall_at_peak"] - m["potential_bed_shortfall_at_peak"]) if valid and d["potential_bed_shortfall_at_peak"] is not None and m["potential_bed_shortfall_at_peak"] is not None else None,
            "comparison_valid": valid,
        }
    ed_changes = []
    for i, row in enumerate(comparison["scenarios"]["disrupted"]["emergency_department"]["by_arrival_bucket"]):
        baseline = comparison["scenarios"]["baseline"]["emergency_department"]["by_arrival_bucket"][i]
        mitigated = comparison["scenarios"]["mitigated"]["emergency_department"]["by_arrival_bucket"][i]
        valid = (row["known_capacity_hospitals"], row["excluded_by_receiving_policy_hospitals"]) == (mitigated["known_capacity_hospitals"], mitigated["excluded_by_receiving_policy_hospitals"])
        baseline_valid = (row["known_capacity_hospitals"], row["excluded_by_receiving_policy_hospitals"]) == (baseline["known_capacity_hospitals"], baseline["excluded_by_receiving_policy_hospitals"])
        ed_changes.append({
            "bucket_id": row["bucket_id"],
            "additional_slots_change_disrupted_vs_baseline": _number(row["estimated_additional_ed_treatment_slots"] - baseline["estimated_additional_ed_treatment_slots"]) if baseline_valid and row["estimated_additional_ed_treatment_slots"] is not None and baseline["estimated_additional_ed_treatment_slots"] is not None else None,
            "potential_shortfall_change_disrupted_vs_baseline": _number(row["potential_slot_shortfall"] - baseline["potential_slot_shortfall"]) if baseline_valid and row["potential_slot_shortfall"] is not None and baseline["potential_slot_shortfall"] is not None else None,
            "baseline_comparison_valid": baseline_valid,
            "additional_slots_change_mitigated_vs_disrupted": _number(mitigated["estimated_additional_ed_treatment_slots"] - row["estimated_additional_ed_treatment_slots"]) if valid and row["estimated_additional_ed_treatment_slots"] is not None and mitigated["estimated_additional_ed_treatment_slots"] is not None else None,
            "potential_shortfall_reduction_mitigated_vs_disrupted": _number(row["potential_slot_shortfall"] - mitigated["potential_slot_shortfall"]) if valid and row["potential_slot_shortfall"] is not None and mitigated["potential_slot_shortfall"] is not None else None,
            "comparison_valid": valid,
        })
    assumptions = [
        "Acute and critical inpatient arrivals default to requiring initial ED treatment; the configured fractions are experimental assumptions.",
        "Arrivals are uniformly distributed within each medical-demand arrival bucket; modeled inpatient stays have fixed severity-specific length of stay.",
        "Additional ED treatment requirements do not include baseline ED visits; estimated additional slots reuse the existing HCAI-based theoretical capacity model.",
        "Potential shortfalls are comparisons of modeled requirements with known estimated resources, not observed denied care, queues, waiting times, or clinical outcomes.",
        "ED shortfalls are not carried between buckets; patient allocation and backlog modeling are out of scope.",
        "Bed requirements are hypothetical concurrent additional patients and do not imply admission or occupancy.",
        "Unknown resource values are excluded from known-value sums and coverage counts are reported. Partial-coverage comparisons are not definitive countywide shortages.",
        "Potentially displaced baseline patients remain separate from additional medical demand.",
        "Aggregate resource sufficiency does not establish geographic accessibility or guarantee access at another hospital.",
    ]
    provenance = {
        "medical_demand": {
            "scenario_metadata": demand["scenario_metadata"],
            "source_layer": "data/processed/la_county_acs2024_population.geojson",
            "exposure_source": f"data/processed/earthquake_exposure/{request.demand.event_id}.json" if request.demand.event_id and request.demand.geographic_distribution == "earthquake_exposure_weighted" else None,
            "event": demand["event"],
            "geographic_distribution": demand["geographic_distribution"],
            "parameters_used": demand["parameters_used"],
            "source_model": "P0.1 deterministic medical demand model",
        },
        "hospital_capacity": {name: value["provenance"] for name, value in capacities.items()},
        "hospital_capacity_scenario_ids": {name: value["scenario_id"] for name, value in capacities.items()},
    }
    result = {
        "schema_version": "1.0",
        "demand": {
            "total_unique_additional_patients": demand["total_estimated_medical_demand"],
            "totals_by_severity": demand["demand_totals_by_severity"],
            "totals_by_arrival_bucket": demand["demand_totals_by_arrival_bucket"],
            "totals_by_severity_and_arrival": demand["demand_totals_by_severity_and_arrival"],
            "arrival_bucket_order": [b.model_dump() for b in request.demand.arrival_distribution],
            "coverage": demand["coverage"],
            "scenario_metadata": demand["scenario_metadata"],
        },
        "scenarios": comparison["scenarios"],
        "mitigation_changes_vs_disrupted": {"inpatient": changes, "emergency_department": ed_changes},
        "resource_requirements": requirements,
        "assumptions_and_limitations": assumptions,
        "source_provenance": provenance,
    }
    # Validate JSON-safe finite numeric tree before API serialization.
    def check(value: Any) -> None:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Assessment output contains a non-finite number.")
        if isinstance(value, dict):
            for child in value.values(): check(child)
        elif isinstance(value, list):
            for child in value: check(child)
    check(result)
    return result
