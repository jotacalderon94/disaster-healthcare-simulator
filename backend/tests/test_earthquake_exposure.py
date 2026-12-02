"""Synthetic validation tests for ShakeMap parsing and spatial exposure."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import geopandas as gpd
import numpy as np
from fastapi import HTTPException
from shapely.geometry import Polygon, box

from app import earthquake_ingestion as earthquake
from app.exposure_model import AREA_CRS, ExposureModelError, calculate_area_weighted_exposure
from app.api.routes import disasters, simulations


def make_synthetic_grid(values: list[float]) -> earthquake.ShakeMapGrid:
    return earthquake.ShakeMapGrid(
        event_attributes={"event_id": "synthetic"},
        root_attributes={"event_id": "synthetic"},
        grid_specification={
            "nlon": "2", "nlat": "2", "lon_min": "0", "lon_max": "1",
            "lat_min": "0", "lat_max": "1", "nominal_lon_spacing": "1", "nominal_lat_spacing": "1",
        },
        field_definitions=({"index": 1, "name": "LON", "units": "dd"}, {"index": 2, "name": "LAT", "units": "dd"}, {"index": 3, "name": "MMI", "units": "intensity"}),
        longitude=np.array([[0.0, 1.0], [0.0, 1.0]]),
        latitude=np.array([[1.0, 1.0], [0.0, 0.0]]),
        values=np.asarray(values, dtype=float),
        value_field_name="MMI",
        value_field_index=3,
        longitude_spacing=1.0,
        latitude_spacing=1.0,
        missing_value_count=0,
    )


def synthetic_classes(count: int = 2) -> list[dict[str, object]]:
    return [{"id": f"zone_{i}", "label": f"Zone {i}", "lower_bound": None, "upper_bound": None, "color": "#000000"} for i in range(count)]


class EarthquakeExposureTests(unittest.TestCase):
    def test_actual_shakemap_field_index_dimensions_and_uncertainty(self):
        cases = {"ci3144585": (422, 511), "ci14383980": (217, 261), "ci39645386": (433, 523)}
        for event_id, dimensions in cases.items():
            folder = earthquake.SHAKEMAP_DIR / event_id
            grid = earthquake.parse_shakemap_grid(folder / "grid.xml")
            uncertainty = earthquake.parse_shakemap_grid(folder / "uncertainty_grid.xml", value_field="STDMMI")
            self.assertEqual(grid.value_grid.shape, dimensions)
            self.assertEqual(grid.value_field_name, "MMI")
            self.assertEqual(grid.value_field_index, 3)
            self.assertEqual(grid.missing_value_count, 0)
            self.assertEqual(uncertainty.value_field_name, "STDMMI")
            self.assertEqual(uncertainty.value_grid.shape, dimensions)
            np.testing.assert_allclose(grid.longitude, uncertainty.longitude)
            np.testing.assert_allclose(grid.latitude, uncertainty.latitude)

    def test_xml_parser_finds_mmi_by_name_and_checks_grid_coordinates(self):
        xml = '''<?xml version="1.0"?><shakemap_grid xmlns="http://earthquake.usgs.gov/eqcenter/shakemap" event_id="synthetic">
<event event_id="synthetic"/><grid_specification lon_min="0" lon_max="1" lat_min="0" lat_max="1" nominal_lon_spacing="1" nominal_lat_spacing="1" nlon="2" nlat="2"/>
<grid_field index="1" name="LON" units="dd"/><grid_field index="2" name="LAT" units="dd"/><grid_field index="3" name="PGA" units="%g"/><grid_field index="4" name="MMI" units="intensity"/>
<grid_data>0 1 0.1 4.2\n1 1 0.2 4.7\n0 0 0.3 5.2\n1 0 0.4 5.7</grid_data></shakemap_grid>'''
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "grid.xml"
            path.write_text(xml, encoding="utf-8")
            parsed = earthquake.parse_shakemap_grid(path)
            self.assertEqual(parsed.value_field_index, 4)
            np.testing.assert_allclose(parsed.value_grid.ravel(), [4.2, 4.7, 5.2, 5.7])
            missing_xml = xml.replace("1 0 0.4 5.7", "1 0 0.4 nan")
            path.write_text(missing_xml, encoding="utf-8")
            missing_parsed = earthquake.parse_shakemap_grid(path)
            self.assertEqual(missing_parsed.missing_value_count, 1)
            self.assertTrue(np.isnan(missing_parsed.value_grid[-1, -1]))
            path.write_text(xml.replace("1 0 0.4 5.7", "1 0.2 0.4 5.7"), encoding="utf-8")
            with self.assertRaises(earthquake.EarthquakeDataError):
                earthquake.parse_shakemap_grid(path)

    def test_intensity_bin_boundaries_are_mutually_exclusive(self):
        expected = [0, 0, 1, 1, 2, 3, 4, 5]
        actual = [earthquake.classify_mmi(value) for value in (4.49, 4.0, 4.5, 5.49, 5.5, 6.5, 7.5, 8.5)]
        self.assertEqual(actual, expected)
        self.assertIsNone(earthquake.classify_mmi(None))

    def test_bilinear_hospital_mmi_sampling_and_coverage(self):
        grid = make_synthetic_grid([1, 2, 3, 4])
        value, covered = earthquake._bilinear_sample(grid, 0.5, 0.5)
        self.assertTrue(covered)
        self.assertAlmostEqual(value, 2.5)
        self.assertEqual(earthquake.classify_mmi(value), 0)
        value, covered = earthquake._bilinear_sample(grid, 2.0, 0.5)
        self.assertFalse(covered)
        self.assertIsNone(value)

    def test_known_synthetic_area_weights_conserve_population(self):
        tracts = gpd.GeoDataFrame(
            {"GEOID": ["tract-1"], "population_estimate": [1000]},
            geometry=[box(0, 0, 2, 1)], crs=AREA_CRS,
        )
        cells = np.asarray([box(0, 0, 1, 1), box(1, 0, 1.5, 1)], dtype=object)
        result = calculate_area_weighted_exposure(tracts, cells, np.array([0, 1]), synthetic_classes())
        self.assertEqual(result["population_by_intensity"][0]["estimated_population"], 500)
        self.assertEqual(result["population_by_intensity"][1]["estimated_population"], 250)
        self.assertEqual(result["population_outside_shakemap_coverage"], 250)
        self.assertEqual(result["population_conservation"]["conserved"], True)
        tract_result = result["tract_results"][0]
        self.assertEqual(tract_result["population_by_intensity"], [500, 250])

    def test_overlapping_cells_cannot_double_count_and_empty_geometry_is_reported(self):
        tracts = gpd.GeoDataFrame(
            {"GEOID": ["tract-1", "tract-2"], "population_estimate": [100, 50]},
            geometry=[box(0, 0, 2, 1), Polygon()], crs=AREA_CRS,
        )
        with self.assertRaises(ExposureModelError):
            calculate_area_weighted_exposure(
                tracts.iloc[[0]], np.asarray([box(0, 0, 1.2, 1), box(1, 0, 2, 1)], dtype=object),
                np.array([0, 1]), synthetic_classes(),
            )
        result = calculate_area_weighted_exposure(
            tracts, np.asarray([box(0, 0, 2, 1)], dtype=object), np.array([0]), synthetic_classes(1),
        )
        self.assertEqual(result["excluded_geometry_count"], 1)
        self.assertEqual(result["excluded_population_estimate"], 50)
        self.assertTrue(result["population_conservation"]["conserved"])

    def test_invalid_polygon_is_repaired_and_counted(self):
        invalid_bowtie = Polygon([(0, 0), (2, 2), (0, 2), (2, 0), (0, 0)])
        tracts = gpd.GeoDataFrame(
            {"GEOID": ["invalid-tract"], "population_estimate": [80]},
            geometry=[invalid_bowtie], crs=AREA_CRS,
        )
        result = calculate_area_weighted_exposure(
            tracts, np.asarray([box(0, 0, 2, 2)], dtype=object), np.array([0]), synthetic_classes(1),
        )
        self.assertEqual(result["repaired_geometry_count"], 1)
        self.assertTrue(result["population_conservation"]["conserved"])

    def test_scenario_and_simulation_routes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            index_path = directory / "index.json"
            result_path = directory / "ci3144585.json"
            index_path.write_text(json.dumps({"supported_scenarios": [{"event_id": "ci3144585"}, {"event_id": "ci14383980"}]}), encoding="utf-8")
            result_path.write_text('{"hazard_type":"earthquake","event":{"event_id":"ci3144585"}}', encoding="utf-8")
            with patch.object(disasters, "SCENARIO_INDEX_PATH", index_path):
                self.assertEqual(len(disasters.earthquake_scenarios()["supported_scenarios"]), 2)
            with patch.object(disasters, "SCENARIO_INDEX_PATH", directory / "missing-index.json"):
                with self.assertRaises(HTTPException) as missing_index:
                    disasters.earthquake_scenarios()
                self.assertEqual(missing_index.exception.status_code, 503)
            with patch.object(simulations, "SCENARIO_INDEX_PATH", index_path), patch.object(simulations, "PROCESSED_DIR", directory):
                self.assertEqual(simulations.exposure(simulations.ExposureRequest(disaster_type="earthquake", event_id="ci3144585"))["event"]["event_id"], "ci3144585")
                with self.assertRaises(HTTPException) as unknown:
                    simulations.exposure(simulations.ExposureRequest(disaster_type="earthquake", event_id="unknown"))
                self.assertEqual(unknown.exception.status_code, 404)
                with self.assertRaises(HTTPException) as wildfire:
                    simulations.exposure(simulations.ExposureRequest(disaster_type="wildfire", event_id="fire-1"))
                self.assertEqual(wildfire.exception.status_code, 501)
                with self.assertRaises(HTTPException) as missing_result:
                    simulations.exposure(simulations.ExposureRequest(disaster_type="earthquake", event_id="ci14383980"))
                self.assertEqual(missing_result.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
