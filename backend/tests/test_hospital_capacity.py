"""Focused deterministic tests for the P0.2 hospital capacity model."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from app import hospital_capacity as capacity
from app.api.routes import simulations


def hospital_properties(**overrides):
    properties = {
        "facility_id": "106190001",
        "hospital_name": "Test Hospital",
        "city": "Los Angeles",
        "emergency_department_level_dec_31": "Basic",
        "total_licensed_beds": 120,
        "general_acute_care_licensed_beds": 100,
        "medical_surgical_licensed_beds": 70,
        "intensive_care_licensed_beds": 20,
        "burn_care_licensed_beds": 0,
        "general_acute_care_licensed_bed_days": 36500,
        "intensive_care_licensed_bed_days": 7300,
        "general_acute_care_census_days": 18250,
        "intensive_care_census_days": 3650,
        "gac_historical_occupancy_proxy": 0.5,
        "icu_historical_occupancy_proxy": 0.5,
        "gac_estimated_average_daily_census": 50,
        "icu_estimated_average_daily_census": 10,
        "gac_estimated_average_unoccupied_licensed_beds_proxy": 50,
        "annual_emergency_department_visits": 36500,
        "reported_operating_days": 365,
        "emergency_treatment_stations_dec_31": 8,
        "utilization_data_quality_flags": [],
    }
    properties.update(overrides)
    return properties


def geojson(*properties):
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": item} for item in properties
    ]}


class HospitalCapacityModelTests(unittest.TestCase):
    def setUp(self):
        self.request = capacity.HospitalCapacityRequest()
        self.source = geojson(hospital_properties())

    def test_baseline_occupancy_and_available_beds(self):
        result = capacity.calculate_hospital_capacity(self.request, self.source)
        hospital = result["hospital_capacity"][0]
        non_icu = hospital["resources"]["non_icu_gac"]
        icu = hospital["resources"]["icu"]
        self.assertEqual(non_icu["licensed_beds_for_resource"], 80)
        self.assertEqual(non_icu["baseline_estimated_occupied_beds"], 40)
        self.assertEqual(non_icu["baseline_estimated_available_beds"], 40)
        self.assertEqual(icu["baseline_estimated_occupied_beds"], 10)
        self.assertEqual(icu["baseline_estimated_available_beds"], 10)
        self.assertEqual(hospital["baseline_inpatient_occupied_beds"], 50)
        self.assertEqual(hospital["baseline_inpatient_available_beds"], 50)

    def test_gac_icu_are_disjoint_pools_and_conserve_gac(self):
        hospital = capacity.calculate_hospital_capacity(self.request, self.source)["hospital_capacity"][0]
        resources = hospital["resources"]
        self.assertEqual(
            resources["non_icu_gac"]["licensed_beds_for_resource"]
            + resources["icu"]["licensed_beds_for_resource"],
            hospital["source_values"]["general_acute_care_licensed_beds"],
        )
        self.assertEqual(
            resources["non_icu_gac"]["baseline_estimated_occupied_beds"]
            + resources["icu"]["baseline_estimated_occupied_beds"],
            hospital["baseline_inpatient_occupied_beds"],
        )

    def test_missing_and_invalid_occupancy_values_remain_unknown(self):
        source = geojson(hospital_properties(
            gac_historical_occupancy_proxy=None,
            general_acute_care_licensed_bed_days=0,
            general_acute_care_census_days=4,
            icu_historical_occupancy_proxy=1.2,
        ))
        hospital = capacity.calculate_hospital_capacity(self.request, source)["hospital_capacity"][0]
        self.assertIsNone(hospital["resources"]["icu"]["baseline_estimated_available_beds"])
        self.assertIsNone(hospital["resources"]["non_icu_gac"]["baseline_estimated_available_beds"])
        self.assertIn("icu_occupancy_above_100_percent", hospital["resources"]["icu"]["data_quality_flags"])

    def test_explicit_zero_bed_resources_are_known_zero_capacity(self):
        source = geojson(hospital_properties(
            general_acute_care_licensed_beds=0,
            intensive_care_licensed_beds=0,
            general_acute_care_licensed_bed_days=0,
            intensive_care_licensed_bed_days=0,
            general_acute_care_census_days=0,
            intensive_care_census_days=0,
            gac_historical_occupancy_proxy=None,
            icu_historical_occupancy_proxy=None,
        ))
        hospital = capacity.calculate_hospital_capacity(self.request, source)["hospital_capacity"][0]
        self.assertEqual(hospital["resources"]["non_icu_gac"]["resource_status"], "zero_capacity")
        self.assertEqual(hospital["resources"]["icu"]["resource_status"], "zero_capacity")
        self.assertEqual(hospital["baseline_inpatient_available_beds"], 0)

    def test_inconsistent_non_icu_occupancy_is_unknown(self):
        source = geojson(hospital_properties(
            general_acute_care_licensed_beds=30,
            intensive_care_licensed_beds=10,
            gac_historical_occupancy_proxy=0.9,
            icu_historical_occupancy_proxy=0.1,
        ))
        hospital = capacity.calculate_hospital_capacity(self.request, source)["hospital_capacity"][0]
        non_icu = hospital["resources"]["non_icu_gac"]
        self.assertIsNone(non_icu["baseline_estimated_available_beds"])
        self.assertIn("derived_non_icu_occupancy_inconsistent_with_gac_minus_icu", non_icu["data_quality_flags"])

    def test_ed_throughput_baseline_and_deficit(self):
        source = geojson(hospital_properties(annual_emergency_department_visits=36500))
        hospital = capacity.calculate_hospital_capacity(self.request, source)["hospital_capacity"][0]
        ed = hospital["emergency_department"]
        self.assertEqual(ed["estimated_baseline_demand_per_day"], 100)
        self.assertEqual(ed["theoretical_daily_service_slots"], 48)
        first = ed["bucket_capacity"][0]
        self.assertEqual(first["theoretical_service_slots"], 12)
        self.assertEqual(first["estimated_baseline_demand"], 25)
        self.assertEqual(first["baseline_demand_deficit"], 13)
        self.assertEqual(first["estimated_additional_service_slots"], 0)

    def test_time_buckets_match_p01_default_and_invalid_buckets_rejected(self):
        result = capacity.calculate_hospital_capacity(self.request, self.source)
        self.assertEqual(
            [row["bucket_id"] for row in result["parameters_used"]["arrival_distribution"]],
            ["0_6_hours", "6_12_hours", "12_24_hours", "24_48_hours"],
        )
        with self.assertRaises(ValidationError):
            capacity.HospitalCapacityRequest(time_horizon_hours=24)

    def test_network_and_local_intervention_precedence_and_displacement(self):
        request = capacity.HospitalCapacityRequest(
            network_intervention={
                "non_icu_gac_capacity_reduction_percent": 50,
                "additional_non_icu_gac_beds": 8,
            },
            hospital_interventions={"106190001": {
                "non_icu_gac_capacity_reduction_percent": 100,
                "additional_non_icu_gac_beds": 0,
            }},
        )
        hospital = capacity.calculate_hospital_capacity(request, self.source)["hospital_capacity"][0]
        non_icu = hospital["resources"]["non_icu_gac"]
        self.assertEqual(non_icu["capacity_reduction_percent"], 100)
        self.assertEqual(non_icu["surge_beds"], 0)
        self.assertEqual(non_icu["effective_capacity_beds"], 0)
        self.assertEqual(non_icu["potentially_displaced_baseline_patients"], 40)

    def test_closure_cannot_be_reopened_and_surge_is_ignored(self):
        request = capacity.HospitalCapacityRequest(
            network_intervention={"closed": True, "additional_icu_beds": 50},
            hospital_interventions={"106190001": {"closed": False, "additional_icu_beds": 10}},
        )
        hospital = capacity.calculate_hospital_capacity(request, self.source)["hospital_capacity"][0]
        self.assertTrue(hospital["emergency_department"]["closed"])
        self.assertFalse(hospital["emergency_department"]["eligible_for_default_emergency_allocation"])
        self.assertEqual(hospital["resources"]["icu"]["effective_capacity_beds"], 0)
        self.assertEqual(hospital["resources"]["icu"]["potentially_displaced_baseline_patients"], 10)
        self.assertIn("surge_ignored_due_to_closure", hospital["resources"]["icu"]["data_quality_flags"])

    def test_closed_hospital_has_known_zero_ed_capacity_even_when_stations_missing(self):
        source = geojson(hospital_properties(emergency_treatment_stations_dec_31=None))
        request = capacity.HospitalCapacityRequest(network_intervention={"closed": True})
        ed = capacity.calculate_hospital_capacity(request, source)["hospital_capacity"][0]["emergency_department"]
        self.assertEqual(ed["effective_treatment_stations"], 0)
        self.assertEqual(ed["bucket_capacity"][0]["theoretical_service_slots"], 0)
        self.assertEqual(ed["bucket_capacity"][0]["baseline_demand_deficit"], 25)

    def test_unverified_ed_levels_are_excluded_and_unknown_station_data_stays_unknown(self):
        source = geojson(hospital_properties(
            emergency_department_level_dec_31="Standby",
            emergency_treatment_stations_dec_31=None,
        ))
        ed = capacity.calculate_hospital_capacity(self.request, source)["hospital_capacity"][0]["emergency_department"]
        self.assertEqual(ed["receiving_eligibility"], "unverified_standby")
        self.assertFalse(ed["eligible_for_default_emergency_allocation"])
        self.assertIsNone(ed["source_treatment_stations"])
        self.assertEqual(ed["bucket_capacity"][0]["availability_status"], "ineligible")
        self.assertIsNone(ed["bucket_capacity"][0]["theoretical_service_slots"])

    def test_invalid_interventions_and_unknown_facility_ids_rejected(self):
        with self.assertRaises(ValidationError):
            capacity.NetworkIntervention(icu_capacity_reduction_percent=101)
        with self.assertRaises(ValidationError):
            capacity.HospitalCapacityRequest(ed_treatment_duration_hours=0)
        request = capacity.HospitalCapacityRequest(hospital_interventions={"999999999": {"closed": True}})
        with self.assertRaisesRegex(ValueError, "Unknown HCAI facility_id"):
            capacity.calculate_hospital_capacity(request, self.source)

    def test_results_are_deterministic_and_validate_response_model(self):
        first = capacity.calculate_hospital_capacity(self.request, self.source)
        second = capacity.calculate_hospital_capacity(self.request, self.source)
        self.assertEqual(first, second)
        different = capacity.calculate_hospital_capacity(
            capacity.HospitalCapacityRequest(ed_treatment_duration_hours=5), self.source
        )
        self.assertNotEqual(first["scenario_id"], different["scenario_id"])
        validated = capacity.HospitalCapacityResponse.model_validate(first)
        self.assertEqual(validated.schema_version, "1.0")

    def test_api_returns_versioned_validated_response(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hospitals.geojson"
            path.write_text(json.dumps(self.source), encoding="utf-8")
            with patch.object(simulations, "HOSPITAL_GEOJSON_PATH", path):
                response = simulations.hospital_capacity(capacity.HospitalCapacityRequest())
        body = response.model_dump()
        self.assertEqual(body["schema_version"], "1.0")
        self.assertEqual(body["hospital_capacity"][0]["facility_id"], "106190001")

    def test_api_rejects_unknown_facility(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hospitals.geojson"
            path.write_text(json.dumps(self.source), encoding="utf-8")
            with patch.object(simulations, "HOSPITAL_GEOJSON_PATH", path):
                with self.assertRaises(HTTPException) as raised:
                    simulations.hospital_capacity(capacity.HospitalCapacityRequest(
                        hospital_interventions={"999999999": {"closed": True}},
                    ))
        self.assertEqual(raised.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
