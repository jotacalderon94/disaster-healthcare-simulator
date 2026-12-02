"""Focused, network-free tests for population ingestion transformations."""

import unittest

import geopandas as gpd
import pandas as pd
from fastapi import HTTPException
from shapely.geometry import Polygon, box

from app.api.routes import population
from app.data_ingestion import (
    DataQualityError,
    join_and_validate_population,
    make_geoid,
    parse_acs_tract_response,
)


def sample_tracts() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {
            "STATEFP": ["06", "06"],
            "COUNTYFP": ["037", "037"],
            "TRACTCE": ["000100", "000200"],
            "GEOID": ["06037000100", "06037000200"],
            "NAME": ["1", "2"],
            "NAMELSAD": ["Census Tract 1", "Census Tract 2"],
            "ALAND": [1_000_000, 2_000_000],
        },
        geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)],
        crs="EPSG:4269",
    )


class PopulationIngestionTests(unittest.TestCase):
    def test_geoid_construction_preserves_leading_zeroes(self) -> None:
        self.assertEqual(make_geoid(6, 37, 100), "06037000100")

    def test_acs_parser_builds_string_geoids_and_numeric_estimates(self) -> None:
        payload = [
            ["NAME", "B01003_001E", "state", "county", "tract"],
            ["Census Tract 1, Los Angeles County, California", "100", "06", "037", "000100"],
        ]
        parsed = parse_acs_tract_response(payload)
        self.assertEqual(parsed.loc[0, "GEOID"], "06037000100")
        self.assertEqual(parsed.loc[0, "population_estimate"], 100)

    def test_join_uses_land_area_and_reports_complete_match(self) -> None:
        estimates = pd.DataFrame(
            {
                "GEOID": ["06037000100", "06037000200"],
                "population_estimate": [100, 200],
            }
        )
        joined, quality = join_and_validate_population(sample_tracts(), estimates, 300)
        self.assertEqual(joined["land_area_sq_km"].tolist(), [1.0, 2.0])
        self.assertEqual(joined["population_density_per_sq_km"].tolist(), [100.0, 100.0])
        self.assertEqual(quality.matched_tracts, 2)
        self.assertEqual(quality.unmatched_tiger_geoid_count, 0)
        self.assertEqual(quality.unmatched_acs_geoid_count, 0)
        self.assertTrue(quality.county_total_matches_tract_sum)

    def test_missing_population_is_rejected_without_zero_fill(self) -> None:
        estimates = pd.DataFrame(
            {
                "GEOID": ["06037000100", "06037000200"],
                "population_estimate": [100, pd.NA],
            }
        )
        with self.assertRaisesRegex(DataQualityError, "missing ACS population estimates"):
            join_and_validate_population(sample_tracts(), estimates, 300)

    def test_unmatched_and_duplicate_geoids_are_rejected(self) -> None:
        estimates = pd.DataFrame(
            {
                "GEOID": ["06037000100", "06037000100", "06037000300"],
                "population_estimate": [100, 100, 300],
            }
        )
        with self.assertRaises(DataQualityError) as raised:
            join_and_validate_population(sample_tracts(), estimates, 400)
        self.assertIn("duplicate ACS GEOID", str(raised.exception))
        self.assertIn("without ACS estimates", str(raised.exception))
        self.assertIn("without TIGER geometry", str(raised.exception))

    def test_invalid_geometry_is_rejected(self) -> None:
        tracts = sample_tracts()
        tracts.loc[0, "geometry"] = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])
        estimates = pd.DataFrame(
            {
                "GEOID": ["06037000100", "06037000200"],
                "population_estimate": [100, 200],
            }
        )
        with self.assertRaisesRegex(DataQualityError, "invalid geometries"):
            join_and_validate_population(tracts, estimates, 300)

    def test_missing_tract_names_and_invalid_land_area_are_rejected(self) -> None:
        tracts = sample_tracts()
        tracts.loc[0, "NAMELSAD"] = None
        tracts.loc[1, "ALAND"] = -1
        estimates = pd.DataFrame(
            {
                "GEOID": ["06037000100", "06037000200"],
                "population_estimate": [100, 200],
            }
        )
        with self.assertRaises(DataQualityError) as raised:
            join_and_validate_population(tracts, estimates, 300)
        self.assertIn("missing tract names", str(raised.exception))
        self.assertIn("negative land area", str(raised.exception))

    def test_population_api_reports_missing_processed_files(self) -> None:
        original_geojson = population.POPULATION_GEOJSON_PATH
        original_metadata = population.POPULATION_METADATA_PATH
        try:
            population.POPULATION_GEOJSON_PATH = original_geojson.with_name("missing.geojson")
            population.POPULATION_METADATA_PATH = original_metadata.with_name("missing.json")
            with self.assertRaises(HTTPException) as geojson_error:
                population.population_tracts()
            with self.assertRaises(HTTPException) as metadata_error:
                population.population_summary()
            self.assertEqual(geojson_error.exception.status_code, 503)
            self.assertEqual(metadata_error.exception.status_code, 503)
            self.assertIn("Run the population ingestion command", geojson_error.exception.detail)
        finally:
            population.POPULATION_GEOJSON_PATH = original_geojson
            population.POPULATION_METADATA_PATH = original_metadata


if __name__ == "__main__":
    unittest.main()
