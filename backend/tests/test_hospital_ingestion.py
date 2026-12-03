"""Focused tests for workbook filtering, consolidation and hospital output."""

import json
import tempfile
import unittest
from collections import Counter
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException

from app import hospital_ingestion as ingestion
from app.api.routes import hospitals as hospital_routes


def duplicate_rows(*, overlap: bool = False) -> pd.DataFrame:
    first = {field: 10 for field in ingestion.ANNUAL_SUM_FIELDS}
    second = {field: 5 for field in ingestion.ANNUAL_SUM_FIELDS}
    first.update({
        "FAC_NO": "001234567", "FAC_OP_PER_BEGIN_DT": date(2025, 1, 1),
        "FAC_OP_PER_END_DT": date(2025, 6, 30), "COUNTY": "Los Angeles",
        "LIC_CAT": "General Acute Care Hospital", "LICENSE_STATUS": "Open",
        "LONGITUDE": -118.2, "LATITUDE": 34.0, "TOT_LIC_BEDS": 100,
        "FAC_NAME": "Old Name", "GAC_SUBTOT_LIC_BEDS": 80,
    })
    second.update({
        "FAC_NO": "001234567", "FAC_OP_PER_BEGIN_DT": date(2025, 6, 1) if overlap else date(2025, 7, 1),
        "FAC_OP_PER_END_DT": date(2025, 12, 31), "COUNTY": "Los Angeles",
        "LIC_CAT": "General Acute Care Hospital", "LICENSE_STATUS": "Open",
        "LONGITUDE": -118.2, "LATITUDE": 34.0, "TOT_LIC_BEDS": 110,
        "FAC_NAME": "Current Name", "GAC_SUBTOT_LIC_BEDS": 90,
    })
    first["ER_TRAFFIC_TOT"] = 10
    second["ER_TRAFFIC_TOT"] = 5
    return pd.DataFrame([first, second])


class HospitalIngestionTests(unittest.TestCase):
    def test_real_workbook_filters_and_resolves_actual_duplicate(self):
        source, nonrespondents, info = ingestion.read_hospital_source()
        target, counts = ingestion._filter_reporting_rows(source)
        normalized = ingestion._normalize_numeric_source_fields(target, Counter())
        hospitals, audit = ingestion.consolidate_reporting_periods(normalized)
        self.assertEqual(info["page_1_6_data_rows"], 503)
        self.assertEqual(counts["los_angeles_county_rows"], 110)
        self.assertEqual(counts["general_acute_care_rows"], 90)
        self.assertEqual(counts["open_license_rows"], 88)
        self.assertEqual(counts["reported_operating_during_2025_rows"], 88)
        self.assertEqual(len(hospitals), 87)
        self.assertEqual(hospitals["FAC_NO"].nunique(), 87)
        self.assertEqual(audit[0]["facility_id"], "106190449")
        merged = hospitals[hospitals.FAC_NO == "106190449"].iloc[0]
        self.assertEqual(merged["GAC_SUBTOT_LIC_BED_DAYS"], 43070)
        self.assertEqual(merged["GAC_SUBTOT_CEN_DAYS"], 16167)
        self.assertEqual(merged["TOT_LIC_BEDS"], 118)
        self.assertEqual(ingestion._nonrespondent_audit(nonrespondents)["excluded_from_hospital_layer"], 2)

    def test_annual_period_totals_are_summed_and_snapshots_use_latest(self):
        result, audit = ingestion.consolidate_reporting_periods(duplicate_rows())
        self.assertEqual(result.loc[0, "ER_TRAFFIC_TOT"], 15)
        self.assertEqual(result.loc[0, "TOT_LIC_BEDS"], 110)
        self.assertEqual(result.loc[0, "FAC_NAME"], "Current Name")
        self.assertEqual(result.loc[0, "__reporting_days"], 365)
        self.assertEqual(audit[0]["reporting_gap_days"], 0)

    def test_missing_segment_metrics_stay_null_and_overlapping_periods_fail(self):
        rows = duplicate_rows()
        rows.loc[1, "ER_TRAFFIC_TOT"] = None
        result, _ = ingestion.consolidate_reporting_periods(rows)
        self.assertIsNone(result.loc[0, "ER_TRAFFIC_TOT"])
        with self.assertRaises(ingestion.HospitalDataQualityError):
            ingestion.consolidate_reporting_periods(duplicate_rows(overlap=True))

    def test_missing_suppressed_values_and_coordinates(self):
        suppressed = Counter()
        self.assertIsNone(ingestion.parse_optional_number(None, source_field="X", suppressed_counts=suppressed))
        self.assertIsNone(ingestion.parse_optional_number("**", source_field="X", suppressed_counts=suppressed))
        self.assertEqual(suppressed["X"], 1)
        self.assertEqual(ingestion.validate_coordinates(-118.25, 34.05), (-118.25, 34.05))
        with self.assertRaises(ingestion.HospitalDataQualityError):
            ingestion.validate_coordinates(-181, 34)

    def test_utilization_zero_denominator_and_suspicious_values(self):
        result, flags = ingestion.calculate_utilization_indicators(
            gac_bed_days=0, gac_census_days=10, icu_bed_days=100,
            icu_census_days=120, operating_days=365,
        )
        self.assertIsNone(result["gac_historical_occupancy_proxy"])
        self.assertIn("gac_census_without_licensed_bed_days", flags)
        self.assertEqual(result["icu_historical_occupancy_proxy"], 1.2)
        self.assertIn("icu_census_exceeds_licensed_bed_days", flags)

    def test_emergency_receiving_classification(self):
        self.assertEqual(ingestion.classify_emergency_receiving("Basic"), (True, "eligible_year_end_ed_level_reported"))
        self.assertEqual(ingestion.classify_emergency_receiving(None), (False, "not_verified_no_year_end_ed_level_reported"))

    def test_geojson_output_and_dataset_artifacts(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            geojson_path = Path(temp_dir) / "hospitals.geojson"
            metadata_path = Path(temp_dir) / "metadata.json"
            metadata = ingestion.build_hospital_dataset(geojson_path=geojson_path, metadata_path=metadata_path)
            collection = json.loads(geojson_path.read_text(encoding="utf-8"))
            self.assertEqual(collection["type"], "FeatureCollection")
            self.assertEqual(len(collection["features"]), 87)
            self.assertEqual(len({f["properties"]["facility_id"] for f in collection["features"]}), 87)
            feature = collection["features"][0]
            self.assertEqual(feature["geometry"]["type"], "Point")
            self.assertEqual(feature["geometry"]["coordinates"][0], feature["properties"]["longitude"])
            json.dumps(collection, allow_nan=False)
            self.assertEqual(metadata["summary"]["hospital_count"], 87)
            self.assertEqual(
                metadata["summary"]["missing_data_counts"]["emergency_treatment_stations_dec_31"],
                16,
            )
            self.assertEqual(
                metadata["summary"]["missing_data_counts"]["emergency_treatment_stations_dec_31"],
                metadata["quality"]["missing_data_counts"]["emergency_treatment_stations_dec_31"],
            )
            self.assertEqual(
                metadata["summary"]["total_reported_emergency_treatment_stations"],
                2188,
            )
            self.assertTrue(metadata_path.is_file())

    def test_api_routes_serve_data_and_return_503_when_missing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            geojson_path = Path(temp_dir) / "hospitals.geojson"
            metadata_path = Path(temp_dir) / "metadata.json"
            geojson_path.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
            metadata_path.write_text('{"reporting_year":2025}', encoding="utf-8")
            with patch.object(hospital_routes, "HOSPITAL_GEOJSON_PATH", geojson_path), patch.object(hospital_routes, "HOSPITAL_METADATA_PATH", metadata_path):
                self.assertEqual(hospital_routes.hospitals_geojson().media_type, "application/geo+json")
                self.assertEqual(hospital_routes.hospitals_summary()["reporting_year"], 2025)
            with patch.object(hospital_routes, "HOSPITAL_GEOJSON_PATH", Path(temp_dir) / "missing.geojson"):
                with self.assertRaises(HTTPException) as raised:
                    hospital_routes.hospitals_geojson()
                self.assertEqual(raised.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
