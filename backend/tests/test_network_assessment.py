"""Focused tests for the composed P0.5 demand/resource assessment."""

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.hospital_capacity import HospitalCapacityRequest
from app.medical_demand import MedicalDemandRequest
from app.network_assessment import (
    NetworkAssessmentRequest,
    calculate_network_assessment,
)
from app.api.routes import simulations
from app.main import app
from unittest.mock import patch


def population():
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"GEOID": "06037000100", "population_estimate": 1000}}
    ]}


def hospital(fid="100000001", **overrides):
    properties = {
        "facility_id": fid, "hospital_name": "Sample", "city": "LA",
        "emergency_department_level_dec_31": "Basic",
        "general_acute_care_licensed_beds": 100, "intensive_care_licensed_beds": 20,
        "general_acute_care_licensed_bed_days": 36500, "intensive_care_licensed_bed_days": 7300,
        "general_acute_care_census_days": 18250, "intensive_care_census_days": 3650,
        "gac_historical_occupancy_proxy": 0.5, "icu_historical_occupancy_proxy": 0.5,
        "annual_emergency_department_visits": 36500, "reported_operating_days": 365,
        "emergency_treatment_stations_dec_31": 8,
    }
    properties.update(overrides)
    return {"type": "Feature", "properties": properties}


def hospitals(*items):
    return {"type": "FeatureCollection", "features": list(items) or [hospital()]}


def assessment_request(*, patients=100, severity=None, buckets=None, disrupted=None, mitigated=None,
                       acute_los=72, critical_los=120, acute_ed=1, critical_ed=1):
    demand = MedicalDemandRequest(
        mode="custom_stress_test", geographic_distribution="population_weighted",
        total_patients=patients,
        severity_distribution=severity or {"ed_only": 0.8, "acute_inpatient": 0.17, "critical_inpatient": 0.03},
        arrival_distribution=buckets or [
            {"bucket_id": "0_6_hours", "start_hour": 0, "end_hour": 6, "proportion": 0.4},
            {"bucket_id": "6_12_hours", "start_hour": 6, "end_hour": 12, "proportion": 0.25},
            {"bucket_id": "12_24_hours", "start_hour": 12, "end_hour": 24, "proportion": 0.2},
            {"bucket_id": "24_48_hours", "start_hour": 24, "end_hour": 48, "proportion": 0.15},
        ],
    )
    capacity_base = dict(
        time_horizon_hours=demand.time_horizon_hours,
        arrival_distribution=[b.model_dump() for b in demand.arrival_distribution],
        acute_inpatient_los_hours=acute_los, critical_inpatient_los_hours=critical_los,
    )
    return NetworkAssessmentRequest(
        demand=demand,
        baseline=HospitalCapacityRequest(**capacity_base),
        disrupted=HospitalCapacityRequest(**{**capacity_base, **(disrupted or {})}),
        mitigated=HospitalCapacityRequest(**{**capacity_base, **(mitigated or disrupted or {})}),
        acute_inpatient_ed_fraction=acute_ed,
        critical_inpatient_ed_fraction=critical_ed,
    )


def run(request, source=None):
    return calculate_network_assessment(request, population(), {}, source or hospitals())


class NetworkAssessmentTests(unittest.TestCase):
    def test_unique_patient_demand_is_conserved_and_ed_use_is_not_added_to_it(self):
        result = run(assessment_request(patients=100))
        self.assertEqual(result["demand"]["total_unique_additional_patients"], 100)
        self.assertAlmostEqual(sum(result["demand"]["totals_by_severity"].values()), 100)
        ed_total = sum(row["additional_ed_treatment_requirements"] for row in result["scenarios"]["baseline"]["emergency_department"]["by_arrival_bucket"])
        self.assertAlmostEqual(ed_total, 100)
        self.assertNotEqual(ed_total, result["demand"]["total_unique_additional_patients"] + 100)

    def test_ed_fraction_and_arrival_buckets(self):
        result = run(assessment_request(patients=100, acute_ed=0, critical_ed=0))
        rows = result["scenarios"]["baseline"]["emergency_department"]["by_arrival_bucket"]
        self.assertEqual([row["bucket_id"] for row in rows], ["0_6_hours", "6_12_hours", "12_24_hours", "24_48_hours"])
        self.assertAlmostEqual(rows[0]["additional_ed_treatment_requirements"], 32)
        self.assertAlmostEqual(rows[1]["additional_ed_treatment_requirements"], 20)

    def test_transferred_2500_patient_scenario_keeps_arrival_distribution(self):
        buckets = [
            {"bucket_id": "0_6_hours", "start_hour": 0, "end_hour": 6, "proportion": 0.50},
            {"bucket_id": "6_12_hours", "start_hour": 6, "end_hour": 12, "proportion": 0.25},
            {"bucket_id": "12_24_hours", "start_hour": 12, "end_hour": 24, "proportion": 0.20},
            {"bucket_id": "24_48_hours", "start_hour": 24, "end_hour": 48, "proportion": 0.05},
        ]
        result = run(assessment_request(patients=2500, buckets=buckets))
        self.assertEqual(result["demand"]["total_unique_additional_patients"], 2500)
        self.assertEqual(list(result["demand"]["totals_by_arrival_bucket"].values()), [1250, 625, 500, 125])
        self.assertEqual(
            result["scenarios"]["disrupted"]["emergency_department"]["by_arrival_bucket"][0]["additional_ed_treatment_requirements"],
            1250,
        )

    def test_uniform_arrival_bed_peak_with_los_longer_than_horizon(self):
        request = assessment_request(patients=100, severity={"ed_only": 0, "acute_inpatient": 1, "critical_inpatient": 0}, acute_los=100)
        result = run(request)
        inpatient = result["scenarios"]["baseline"]["inpatient"]["non_icu_gac"]
        self.assertAlmostEqual(inpatient["peak_additional_bed_requirement"], 100)

    def test_beds_release_with_los_shorter_than_horizon(self):
        buckets = [
            {"bucket_id": "first", "start_hour": 0, "end_hour": 24, "proportion": 0.5},
            {"bucket_id": "second", "start_hour": 24, "end_hour": 48, "proportion": 0.5},
        ]
        request = assessment_request(patients=100, buckets=buckets,
            severity={"ed_only": 0, "acute_inpatient": 1, "critical_inpatient": 0}, acute_los=12)
        rows = run(request)["scenarios"]["baseline"]["inpatient"]["non_icu_gac"]["concurrent_additional_bed_requirements_by_time_bucket"]
        self.assertAlmostEqual(rows[0]["requirement_at_end"], 25)
        self.assertAlmostEqual(rows[1]["requirement_at_end"], 25)

    def test_zero_demand_and_zero_capacity_are_json_safe(self):
        result = run(assessment_request(patients=0), hospitals(hospital(
            emergency_treatment_stations_dec_31=0,
            general_acute_care_licensed_beds=0, intensive_care_licensed_beds=0,
            general_acute_care_licensed_bed_days=0, intensive_care_licensed_bed_days=0,
            general_acute_care_census_days=0, intensive_care_census_days=0,
            gac_historical_occupancy_proxy=None, icu_historical_occupancy_proxy=None,
        )))
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["demand"]["total_unique_additional_patients"], 0)
        self.assertIsNone(result["scenarios"]["baseline"]["inpatient"]["icu"]["resource_pressure_ratio_at_peak"])

    def test_positive_demand_with_known_zero_capacity_has_shortfall_and_no_ratio(self):
        source = hospitals(hospital(
            emergency_treatment_stations_dec_31=0,
            general_acute_care_licensed_beds=0, intensive_care_licensed_beds=0,
            general_acute_care_licensed_bed_days=0, intensive_care_licensed_bed_days=0,
            general_acute_care_census_days=0, intensive_care_census_days=0,
            gac_historical_occupancy_proxy=None, icu_historical_occupancy_proxy=None,
        ))
        result = run(assessment_request(patients=100), source)
        ed = result["scenarios"]["baseline"]["emergency_department"]["by_arrival_bucket"][0]
        beds = result["scenarios"]["baseline"]["inpatient"]["non_icu_gac"]
        self.assertEqual(ed["potential_slot_shortfall"], 40)
        self.assertIsNone(ed["resource_pressure_ratio"])
        self.assertEqual(beds["potential_bed_shortfall_at_peak"], 17)
        self.assertIsNone(beds["resource_pressure_ratio_at_peak"])
        requirements = result["resource_requirements"]["disrupted"]
        self.assertEqual(requirements["emergency_department"]["additional_treatment_slots"], 40)
        self.assertEqual(requirements["emergency_department"]["theoretical_station_lower_bound"], 27)
        self.assertEqual(requirements["emergency_department"]["model_verified_additional_stations_per_hospital"], 44)
        self.assertEqual(requirements["inpatient"]["non_icu_gac"]["additional_beds_lower_bound"], 17)
        self.assertEqual(requirements["inpatient"]["non_icu_gac"]["model_verified_additional_beds_per_hospital"], 17)

    def test_unknown_capacity_is_not_treated_as_zero(self):
        source = hospitals(hospital(general_acute_care_licensed_beds=None))
        result = run(assessment_request(), source)
        row = result["scenarios"]["baseline"]["inpatient"]["non_icu_gac"]
        self.assertEqual(row["known_capacity_hospitals"], 0)
        self.assertIsNone(row["estimated_available_beds"])
        self.assertIsNone(row["potential_bed_shortfall_at_peak"])

    def test_identical_scenario_configurations_are_identical(self):
        result = run(assessment_request())
        self.assertEqual(result["scenarios"]["baseline"], result["scenarios"]["disrupted"])
        self.assertEqual(result["scenarios"]["disrupted"], result["scenarios"]["mitigated"])

    def test_reductions_do_not_improve_capacity_and_added_resources_do_not_worsen_shortfall(self):
        reduced = {"network_intervention": {"non_icu_gac_capacity_reduction_percent": 50}}
        baseline_result = run(assessment_request())
        reduced_result = run(assessment_request(disrupted=reduced, mitigated={"network_intervention": {
            "non_icu_gac_capacity_reduction_percent": 50, "additional_non_icu_gac_beds": 20,
        }}))
        b = baseline_result["scenarios"]["baseline"]["inpatient"]["non_icu_gac"]
        d = reduced_result["scenarios"]["disrupted"]["inpatient"]["non_icu_gac"]
        m = reduced_result["scenarios"]["mitigated"]["inpatient"]["non_icu_gac"]
        self.assertLessEqual(d["estimated_available_beds"], b["estimated_available_beds"])
        self.assertLessEqual(m["potential_bed_shortfall_at_peak"], d["potential_bed_shortfall_at_peak"])

    def test_mitigation_must_retain_disruption(self):
        with self.assertRaisesRegex(ValidationError, "retain disrupted network capacity reductions"):
            assessment_request(
                disrupted={"network_intervention": {"icu_capacity_reduction_percent": 20}},
                mitigated={"network_intervention": {}},
            )

    def test_mismatched_temporal_buckets_rejected(self):
        request = assessment_request()
        bad = request.baseline.model_copy(update={"arrival_distribution": [
            request.baseline.arrival_distribution[0].model_copy(update={"bucket_id": "different"}),
            *request.baseline.arrival_distribution[1:],
        ]})
        with self.assertRaisesRegex(ValidationError, "exactly match"):
            request.model_copy(update={"baseline": bad}).model_validate({
                **request.model_dump(), "baseline": bad.model_dump(),
            })

    def test_api_validation_and_response(self):
        request = assessment_request()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            population_path, hospital_path = root / "population.json", root / "hospitals.json"
            population_path.write_text(json.dumps(population()), encoding="utf-8")
            hospital_path.write_text(json.dumps(hospitals()), encoding="utf-8")
            with patch.object(simulations, "POPULATION_GEOJSON_PATH", population_path), \
                 patch.object(simulations, "HOSPITAL_GEOJSON_PATH", hospital_path):
                client = TestClient(app)
                response = client.post("/api/simulations/network-assessment", json=request.model_dump(mode="json"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["schema_version"], "1.0")
                invalid = request.model_dump(mode="json")
                invalid["unexpected"] = True
                rejected = client.post("/api/simulations/network-assessment", json=invalid)
                self.assertEqual(rejected.status_code, 422)


if __name__ == "__main__":
    unittest.main()
