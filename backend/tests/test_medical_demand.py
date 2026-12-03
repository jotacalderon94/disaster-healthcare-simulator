"""Tests for deterministic medical-demand allocation and API validation."""

import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes import simulations
from app.medical_demand import (
    MedicalDemandDataError,
    MedicalDemandError,
    MedicalDemandRequest,
    MedicalDemandResponse,
    calculate_medical_demand,
)


GEOIDS = ["06037000001", "06037000002"]
POPULATIONS = [100.0, 200.0]


def population_data() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"GEOID": geoid, "population_estimate": population}, "geometry": None}
            for geoid, population in zip(GEOIDS, POPULATIONS, strict=True)
        ],
    }


def artifact(event_id: str, bins: list[list[float]], outside: list[float] | None = None) -> dict:
    outside = outside or [0.0] * len(GEOIDS)
    tracts = []
    for geoid, population, intensities, outside_population in zip(
        GEOIDS, POPULATIONS, bins, outside, strict=True
    ):
        tracts.append({
            "geoid": geoid,
            "population_estimate": population,
            "population_by_intensity": intensities,
            "population_outside_shakemap_coverage": outside_population,
            "coverage_fraction": (population - outside_population) / population if population else 1.0,
            "excluded_population_estimate": 0.0,
        })
    return {
        "schema_version": "1.0",
        "event": {
            "event_id": event_id,
            "name": event_id,
            "event_timestamp": "1994-01-17T12:30:55Z",
            "magnitude": 6.7,
            "magnitude_type": "mw",
            "depth_km": 18.0,
            "epicenter": {"longitude": -118.5, "latitude": 34.2},
        },
        "population_exposure": {"tract_results": tracts},
        "coverage": {"covered_area_percent": 90.0},
    }


def all_exposed_bins(first_bin: int, second_bin: int, *, first: float = 100, second: float = 200) -> list[list[float]]:
    bins = [[0.0] * 6 for _ in GEOIDS]
    bins[0][first_bin] = first
    bins[1][second_bin] = second
    return bins


def custom_request(**updates) -> MedicalDemandRequest:
    values = {
        "mode": "custom_stress_test",
        "total_patients": 90,
        "geographic_distribution": "population_weighted",
    }
    values.update(updates)
    return MedicalDemandRequest(**values)


def historical_request(**updates) -> MedicalDemandRequest:
    values = {
        "mode": "historical_reference",
        "event_id": "eq1",
        "historical_reference": {
            "reference_value_patients": 100,
            "demand_basis": "patients_seeking_care",
            "source_reference": "Caller-supplied scenario anchor",
            "reference_event_id": "eq2",
            "geographic_coverage": "Los Angeles County",
            "observation_period": "reference period not independently verified",
            "outcome_measured": "Patients seeking care",
            "known_limitations": ["Assumption-based fixture reference"],
            "verified": False,
        },
    }
    values.update(updates)
    return MedicalDemandRequest(**values)


class MedicalDemandTests(unittest.TestCase):
    def test_population_weighted_demand_distribution(self) -> None:
        result = calculate_medical_demand(custom_request(), population_data(), {})
        tracts = result["demand_by_tract"]
        self.assertAlmostEqual(tracts[0]["demand_total"], 30)
        self.assertAlmostEqual(tracts[1]["demand_total"], 60)
        self.assertEqual(tracts[0]["weighted_exposure_score"], None)

    def test_earthquake_weighted_demand_distribution(self) -> None:
        request = custom_request(
            total_patients=100,
            geographic_distribution="earthquake_exposure_weighted",
            event_id="eq1",
        )
        result = calculate_medical_demand(
            request,
            population_data(),
            {"eq1": artifact("eq1", all_exposed_bins(1, 2))},
        )
        self.assertAlmostEqual(result["demand_by_tract"][0]["demand_total"], 20)
        self.assertAlmostEqual(result["demand_by_tract"][1]["demand_total"], 80)

    def test_conservation_across_tract_severity_temporal_and_joint_distributions(self) -> None:
        result = calculate_medical_demand(custom_request(), population_data(), {})
        self.assertAlmostEqual(result["conservation"]["tract_demand_sum"], 90)
        self.assertAlmostEqual(result["conservation"]["severity_demand_sum"], 90)
        self.assertAlmostEqual(result["conservation"]["arrival_demand_sum"], 90)
        self.assertAlmostEqual(result["conservation"]["severity_arrival_demand_sum"], 90)
        for index, key in enumerate(result["severity_category_order"]):
            self.assertAlmostEqual(result["demand_totals_by_severity"][key], 90 * [0.8, 0.17, 0.03][index])
            self.assertAlmostEqual(sum(tract["demand_by_severity"][index] for tract in result["demand_by_tract"]), result["demand_totals_by_severity"][key])

    def test_zero_demand_is_valid_and_conserved(self) -> None:
        request = custom_request(total_patients=0)
        result = calculate_medical_demand(request, population_data(), {})
        self.assertEqual(result["total_estimated_medical_demand"], 0)
        self.assertEqual([tract["demand_total"] for tract in result["demand_by_tract"]], [0, 0])

    def test_zero_weighted_exposure_does_not_fall_back_to_uniform(self) -> None:
        request = custom_request(geographic_distribution="earthquake_exposure_weighted", event_id="eq0")
        zero_risk_bins = all_exposed_bins(0, 0)
        with self.assertRaisesRegex(MedicalDemandError, "zero"):
            calculate_medical_demand(request, population_data(), {"eq0": artifact("eq0", zero_risk_bins)})

    def test_zero_demand_with_zero_weighted_exposure_is_valid(self) -> None:
        request = custom_request(total_patients=0, geographic_distribution="earthquake_exposure_weighted", event_id="eq0")
        zero_risk_bins = all_exposed_bins(0, 0)
        result = calculate_medical_demand(request, population_data(), {"eq0": artifact("eq0", zero_risk_bins)})
        self.assertEqual(result["total_estimated_medical_demand"], 0)

    def test_negative_and_nonfinite_patient_counts_are_rejected(self) -> None:
        for value in [-1, math.nan, math.inf, -math.inf]:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                custom_request(total_patients=value)

    def test_negative_and_nonfinite_model_parameters_are_rejected(self) -> None:
        valid_weights = {
            "mmi_below_4_5": 0,
            "mmi_4_5_to_5_5": 1,
            "mmi_5_5_to_6_5": 2,
            "mmi_6_5_to_7_5": 5,
            "mmi_7_5_to_8_5": 15,
            "mmi_8_5_and_above": 40,
        }
        for bad_weight in (-1, math.nan, math.inf):
            weights = dict(valid_weights, **{"mmi_4_5_to_5_5": bad_weight})
            with self.subTest(bad_weight=bad_weight), self.assertRaises(ValidationError):
                custom_request(intensity_weights=weights)
        with self.assertRaises(ValidationError):
            custom_request(time_horizon_hours=math.inf, arrival_distribution=[
                {"bucket_id": "all", "start_hour": 0, "end_hour": math.inf, "proportion": 1},
            ])

    def test_invalid_severity_and_arrival_proportions_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            custom_request(severity_distribution={"ed_only": 0.7, "acute_inpatient": 0.1, "critical_inpatient": 0.1})
        with self.assertRaises(ValidationError):
            custom_request(arrival_distribution=[
                {"bucket_id": "a", "start_hour": 0, "end_hour": 24, "proportion": 0.9},
                {"bucket_id": "b", "start_hour": 24, "end_hour": 48, "proportion": 0.2},
            ])

    def test_rounding_tolerance_is_normalized_before_allocation(self) -> None:
        request = custom_request(
            severity_distribution={"ed_only": 0.8, "acute_inpatient": 0.17, "critical_inpatient": 0.0300000005},
            arrival_distribution=[
                {"bucket_id": "a", "start_hour": 0, "end_hour": 24, "proportion": 0.5000000005},
                {"bucket_id": "b", "start_hour": 24, "end_hour": 48, "proportion": 0.5},
            ],
        )
        result = calculate_medical_demand(request, population_data(), {})
        self.assertAlmostEqual(sum(result["demand_totals_by_severity"].values()), 90)
        self.assertAlmostEqual(sum(result["demand_totals_by_arrival_bucket"].values()), 90)

    def test_overlapping_or_gapped_arrival_buckets_are_rejected(self) -> None:
        bad_buckets = [
            {"bucket_id": "a", "start_hour": 0, "end_hour": 8, "proportion": 0.5},
            {"bucket_id": "b", "start_hour": 7, "end_hour": 48, "proportion": 0.5},
        ]
        with self.assertRaises(ValidationError):
            custom_request(arrival_distribution=bad_buckets)

    def test_duplicate_arrival_bucket_ids_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "bucket_id values must be unique"):
            custom_request(arrival_distribution=[
                {"bucket_id": "same", "start_hour": 0, "end_hour": 24, "proportion": 0.5},
                {"bucket_id": "same", "start_hour": 24, "end_hour": 48, "proportion": 0.5},
            ])

    def test_alternative_horizon_requires_compatible_distribution(self) -> None:
        with self.assertRaisesRegex(ValidationError, "requires a compatible"):
            custom_request(time_horizon_hours=24)
        request = custom_request(
            time_horizon_hours=24,
            arrival_distribution=[
                {"bucket_id": "0_8", "start_hour": 0, "end_hour": 8, "proportion": 0.5},
                {"bucket_id": "8_24", "start_hour": 8, "end_hour": 24, "proportion": 0.5},
            ],
        )
        self.assertEqual(request.time_horizon_hours, 24)

    def test_incomplete_earthquake_coverage_is_reported_as_unknown_not_zero(self) -> None:
        exposure = all_exposed_bins(1, 2, first=100, second=100)
        result = calculate_medical_demand(
            custom_request(total_patients=100, geographic_distribution="earthquake_exposure_weighted", event_id="partial"),
            population_data(),
            {"partial": artifact("partial", exposure, outside=[0, 100])},
        )
        self.assertEqual(result["coverage"]["status"], "incomplete")
        self.assertEqual(result["coverage"]["population_outside_shakemap_coverage"], 100)
        self.assertFalse(result["coverage"]["uncovered_or_excluded_population_is_zero"])
        self.assertTrue(any("does not treat it as zero" in warning for warning in result["assumptions_and_warnings"]))

    def test_custom_population_weighted_scenario_needs_no_event(self) -> None:
        request = custom_request()
        result = calculate_medical_demand(request, population_data(), {})
        self.assertIsNone(result["event"])
        self.assertEqual(result["coverage"]["status"], "not_applicable_population_weighted")

    def test_historical_reference_scaling_uses_relative_weighted_exposure(self) -> None:
        request = historical_request(scale_by_relative_exposure=True)
        reference = artifact("eq2", all_exposed_bins(2, 1))  # 400 weighted residents
        target = artifact("eq1", all_exposed_bins(1, 2))  # 500 weighted residents
        result = calculate_medical_demand(request, population_data(), {"eq1": target, "eq2": reference})
        self.assertAlmostEqual(result["parameters_used"]["relative_weighted_exposure_ratio"], 1.25)
        self.assertAlmostEqual(result["total_estimated_medical_demand"], 125)
        self.assertEqual(result["scenario_metadata"]["calibration_status"], "assumption_based_unverified_reference")
        self.assertTrue(any("unvalidated modeling assumption" in warning for warning in result["assumptions_and_warnings"]))
        self.assertEqual(MedicalDemandResponse.model_validate(result).historical_reference.verified, False)

    def test_historical_need_applies_care_seeking_fraction_once(self) -> None:
        reference = historical_request().historical_reference.model_copy(update={
            "demand_basis": "people_needing_medical_attention",
            "reference_value_patients": 100,
        })
        request = historical_request(historical_reference=reference.model_dump(), care_seeking_fraction=0.25)
        result = calculate_medical_demand(
            request,
            population_data(),
            {"eq1": artifact("eq1", all_exposed_bins(1, 2)), "eq2": artifact("eq2", all_exposed_bins(1, 2))},
        )
        self.assertEqual(result["total_estimated_medical_need"], 100)
        self.assertEqual(result["total_estimated_medical_demand"], 25)

    def test_care_seeking_fraction_is_rejected_when_reference_already_counts_seekers(self) -> None:
        with self.assertRaisesRegex(ValidationError, "Do not apply care_seeking_fraction"):
            historical_request(care_seeking_fraction=0.5)
        with self.assertRaisesRegex(ValidationError, "already represent patients seeking care"):
            custom_request(care_seeking_fraction=0.5)

    def test_identical_requests_produce_identical_results(self) -> None:
        request = custom_request(total_patients=101.25)
        first = calculate_medical_demand(request, population_data(), {})
        second = calculate_medical_demand(request, population_data(), {})
        self.assertEqual(first, second)
        validated = MedicalDemandResponse.model_validate(first)
        self.assertEqual(validated.total_estimated_medical_demand, 101.25)

    def test_missing_processed_population_dataset_returns_503(self) -> None:
        request = custom_request()
        with patch.object(simulations, "POPULATION_GEOJSON_PATH", Path("missing-population.geojson")):
            with self.assertRaises(HTTPException) as raised:
                simulations.medical_demand(request)
        self.assertEqual(raised.exception.status_code, 503)

    def test_invalid_event_id_returns_404(self) -> None:
        request = custom_request(geographic_distribution="earthquake_exposure_weighted", event_id="invalid")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            population_path = root / "population.json"
            registry_path = root / "scenarios.json"
            population_path.write_text(json.dumps(population_data()), encoding="utf-8")
            registry_path.write_text(json.dumps({"supported_scenarios": [{"event_id": "eq1"}]}), encoding="utf-8")
            with (
                patch.object(simulations, "POPULATION_GEOJSON_PATH", population_path),
                patch.object(simulations, "SCENARIO_INDEX_PATH", registry_path),
            ):
                with self.assertRaises(HTTPException) as raised:
                    simulations.medical_demand(request)
        self.assertEqual(raised.exception.status_code, 404)

    def test_missing_exposure_schema_and_population_mismatch_fail_explicitly(self) -> None:
        request = custom_request(geographic_distribution="earthquake_exposure_weighted", event_id="eq1")
        malformed = artifact("eq1", all_exposed_bins(1, 2))
        malformed["population_exposure"]["tract_results"].pop()
        with self.assertRaisesRegex(MedicalDemandDataError, "missing 1 population tracts"):
            calculate_medical_demand(request, population_data(), {"eq1": malformed})

    def test_missing_processed_exposure_artifact_returns_503(self) -> None:
        request = custom_request(geographic_distribution="earthquake_exposure_weighted", event_id="eq1")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            population_path = root / "population.json"
            registry_path = root / "scenarios.json"
            population_path.write_text(json.dumps(population_data()), encoding="utf-8")
            registry_path.write_text(json.dumps({"supported_scenarios": [{"event_id": "eq1"}]}), encoding="utf-8")
            with (
                patch.object(simulations, "POPULATION_GEOJSON_PATH", population_path),
                patch.object(simulations, "SCENARIO_INDEX_PATH", registry_path),
                patch.object(simulations, "PROCESSED_DIR", root / "exposure"),
            ):
                with self.assertRaises(HTTPException) as raised:
                    simulations.medical_demand(request)
        self.assertEqual(raised.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
