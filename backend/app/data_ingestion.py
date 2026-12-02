"""Build a validated Los Angeles County 2024 ACS tract population layer.

Run from ``backend`` with ``python -m app.data_ingestion``. The script reads
the local TIGER/Line archive and writes processed files under ``data/processed``.
It does not run as part of FastAPI startup or frontend requests.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import requests

LOGGER = logging.getLogger("population_ingestion")
ROOT_DIR = Path(__file__).resolve().parents[2]
TIGER_ZIP_PATH = ROOT_DIR / "data" / "raw" / "tl_2024_06_tract.zip"
PROCESSED_DIR = ROOT_DIR / "data" / "processed"
POPULATION_GEOJSON_PATH = PROCESSED_DIR / "la_county_acs2024_population.geojson"
POPULATION_METADATA_PATH = PROCESSED_DIR / "la_county_acs2024_population_metadata.json"
CENSUS_API_URL = "https://api.census.gov/data/2024/acs/acs5"
STATE_FIPS = "06"
COUNTY_FIPS = "037"
POPULATION_VARIABLE = "B01003_001E"
API_TIMEOUT_SECONDS = 30


class PopulationIngestionError(RuntimeError):
    """Base error for expected pipeline failures."""


class DataQualityError(PopulationIngestionError):
    """Raised when source records fail required quality checks."""


class CensusAPIError(PopulationIngestionError):
    """Raised for Census API failures without leaking request parameters."""


@dataclass(frozen=True)
class DataQualityReport:
    tiger_county_tracts: int
    acs_county_tracts: int
    matched_tracts: int
    unmatched_tiger_geoid_count: int
    unmatched_acs_geoid_count: int
    missing_population_count: int
    duplicate_tiger_geoid_count: int
    duplicate_acs_geoid_count: int
    invalid_geometry_count: int
    empty_geometry_count: int
    missing_geometry_count: int
    missing_tract_name_count: int
    missing_land_area_count: int
    negative_land_area_count: int
    zero_land_area_count: int
    county_total_matches_tract_sum: bool
    county_population_estimate: int
    tract_population_sum: int


def load_census_api_key(env_path: Path | None = None) -> str:
    """Read the API key from process environment or backend/.env, without logging it."""
    key = os.environ.get("CENSUS_API_KEY", "").strip()
    if key:
        return key

    env_file = env_path or ROOT_DIR / "backend" / ".env"
    if env_file.is_file():
        for raw_line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name.strip() != "CENSUS_API_KEY":
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            value = value.split(" #", 1)[0].strip()
            if value:
                return value
    raise PopulationIngestionError(
        "CENSUS_API_KEY is not set; provide it in the process environment or backend/.env."
    )


def _as_padded_code(value: Any, width: int, field: str) -> str:
    if pd.isna(value):
        raise DataQualityError(f"Missing {field} in a geographic identifier.")
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text.isdigit() or len(text) > width:
        raise DataQualityError(f"Invalid {field} in a geographic identifier.")
    return text.zfill(width)


def make_geoid(state: Any, county: Any, tract: Any) -> str:
    """Construct an 11-character Census tract GEOID without losing leading zeros."""
    return (
        _as_padded_code(state, 2, "state FIPS")
        + _as_padded_code(county, 3, "county FIPS")
        + _as_padded_code(tract, 6, "tract code")
    )


def read_tiger_county(path: Path = TIGER_ZIP_PATH) -> gpd.GeoDataFrame:
    """Read the supplied TIGER archive and select Los Angeles County tracts."""
    if not path.is_file():
        raise PopulationIngestionError(f"TIGER/Line archive not found: {path}")
    try:
        source = gpd.read_file(f"zip://{path.resolve().as_posix()}")
    except Exception as exc:
        raise PopulationIngestionError(
            f"Unable to read TIGER/Line archive ({type(exc).__name__})."
        ) from None

    required = {
        "STATEFP", "COUNTYFP", "TRACTCE", "GEOID", "NAME", "NAMELSAD", "ALAND", "geometry"
    }
    missing_fields = sorted(required - set(source.columns))
    if missing_fields:
        raise DataQualityError(
            "TIGER/Line schema is missing required fields: " + ", ".join(missing_fields)
        )

    source = source.copy()
    source["STATEFP"] = source["STATEFP"].astype("string").str.zfill(2)
    source["COUNTYFP"] = source["COUNTYFP"].astype("string").str.zfill(3)
    source["TRACTCE"] = source["TRACTCE"].astype("string").str.zfill(6)
    county = source.loc[
        source["STATEFP"].eq(STATE_FIPS) & source["COUNTYFP"].eq(COUNTY_FIPS)
    ].copy()
    county["GEOID"] = [
        make_geoid(state, county_code, tract)
        for state, county_code, tract in zip(
            county["STATEFP"], county["COUNTYFP"], county["TRACTCE"], strict=True
        )
    ]
    if county.empty:
        raise DataQualityError("The TIGER/Line archive contains no Los Angeles County tracts.")
    return county


def parse_acs_tract_response(payload: Any) -> pd.DataFrame:
    """Convert Census API rows to tract GEOIDs and numeric estimates."""
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[0], list):
        raise CensusAPIError("Census API returned an empty or malformed tract response.")
    header = payload[0]
    required = {"state", "county", "tract", POPULATION_VARIABLE}
    if not required.issubset(header):
        raise CensusAPIError("Census API tract response is missing required columns.")
    try:
        frame = pd.DataFrame(payload[1:], columns=header)
        frame["GEOID"] = [
            make_geoid(state, county, tract)
            for state, county, tract in zip(
                frame["state"], frame["county"], frame["tract"], strict=True
            )
        ]
        frame["population_estimate"] = pd.to_numeric(
            frame[POPULATION_VARIABLE], errors="coerce"
        )
        frame.loc[frame["population_estimate"] < 0, "population_estimate"] = pd.NA
    except (ValueError, TypeError, DataQualityError) as exc:
        raise CensusAPIError(
            f"Census API tract response has invalid values ({type(exc).__name__})."
        ) from None
    return frame[["GEOID", "population_estimate"]]


def parse_acs_county_response(payload: Any) -> int:
    """Read the single county-level ACS population estimate for QA comparison."""
    if not isinstance(payload, list) or len(payload) != 2 or not isinstance(payload[0], list):
        raise CensusAPIError("Census API returned an empty or malformed county response.")
    header = payload[0]
    if POPULATION_VARIABLE not in header:
        raise CensusAPIError("Census API county response is missing the population estimate.")
    try:
        index = header.index(POPULATION_VARIABLE)
        estimate = int(payload[1][index])
    except (ValueError, TypeError, IndexError):
        raise CensusAPIError("Census API county population estimate is invalid.") from None
    if estimate < 0:
        raise CensusAPIError("Census API county population estimate is unavailable.")
    return estimate


def _request_census(payload_params: dict[str, str], session: Any = requests) -> Any:
    try:
        response = session.get(
            CENSUS_API_URL, params=payload_params, timeout=API_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        # Do not include the exception text: request URLs can contain the API key.
        raise CensusAPIError(
            f"Census API request failed ({type(exc).__name__}); check network access and key configuration."
        ) from None


def fetch_acs_tracts(api_key: str, session: Any = requests) -> pd.DataFrame:
    payload = _request_census(
        {
            "get": f"NAME,{POPULATION_VARIABLE}",
            "for": "tract:*",
            "in": f"state:{STATE_FIPS} county:{COUNTY_FIPS}",
            "key": api_key,
        },
        session=session,
    )
    return parse_acs_tract_response(payload)


def fetch_acs_county_population(api_key: str, session: Any = requests) -> int:
    payload = _request_census(
        {
            "get": POPULATION_VARIABLE,
            "for": f"county:{COUNTY_FIPS}",
            "in": f"state:{STATE_FIPS}",
            "key": api_key,
        },
        session=session,
    )
    return parse_acs_county_response(payload)


def join_and_validate_population(
    tracts: gpd.GeoDataFrame,
    estimates: pd.DataFrame,
    county_population_estimate: int,
) -> tuple[gpd.GeoDataFrame, DataQualityReport]:
    """Join tract estimates to TIGER geometries and calculate quality counts."""
    tiger_duplicates = int(tracts["GEOID"].duplicated(keep=False).sum())
    acs_duplicates = int(estimates["GEOID"].duplicated(keep=False).sum())
    tiger_geoids = set(tracts["GEOID"].astype(str))
    acs_geoids = set(estimates["GEOID"].astype(str))
    unmatched_tiger = tiger_geoids - acs_geoids
    unmatched_acs = acs_geoids - tiger_geoids
    missing_population = int(estimates["population_estimate"].isna().sum())

    if tracts.geometry.isna().any():
        missing_geometry_count = int(tracts.geometry.isna().sum())
    else:
        missing_geometry_count = 0
    invalid_geometry_count = int((~tracts.geometry.is_valid & tracts.geometry.notna()).sum())
    empty_geometry_count = int((tracts.geometry.is_empty & tracts.geometry.notna()).sum())
    land_area = pd.to_numeric(tracts["ALAND"], errors="coerce")
    missing_tract_name_count = int(
        (tracts["NAME"].isna() | tracts["NAMELSAD"].isna()).sum()
    )
    missing_land_area_count = int(land_area.isna().sum())
    negative_land_area_count = int((land_area < 0).sum())
    zero_land_area_count = int((land_area == 0).sum())

    # Deduplicate only for computing a diagnostic matched count; duplicate source
    # records remain a hard validation error below and are never written out.
    matched = tracts.drop_duplicates("GEOID").merge(
        estimates.drop_duplicates("GEOID"),
        on="GEOID",
        how="inner",
        validate="one_to_one",
    )
    tract_population_sum = (
        int(matched["population_estimate"].sum())
        if matched["population_estimate"].notna().all()
        else 0
    )
    report = DataQualityReport(
        tiger_county_tracts=len(tracts),
        acs_county_tracts=len(estimates),
        matched_tracts=len(matched),
        unmatched_tiger_geoid_count=len(unmatched_tiger),
        unmatched_acs_geoid_count=len(unmatched_acs),
        missing_population_count=missing_population,
        duplicate_tiger_geoid_count=tiger_duplicates,
        duplicate_acs_geoid_count=acs_duplicates,
        invalid_geometry_count=invalid_geometry_count,
        empty_geometry_count=empty_geometry_count,
        missing_geometry_count=missing_geometry_count,
        missing_tract_name_count=missing_tract_name_count,
        missing_land_area_count=missing_land_area_count,
        negative_land_area_count=negative_land_area_count,
        zero_land_area_count=zero_land_area_count,
        county_total_matches_tract_sum=tract_population_sum == county_population_estimate,
        county_population_estimate=county_population_estimate,
        tract_population_sum=tract_population_sum,
    )

    problems: list[str] = []
    if tiger_duplicates:
        problems.append(f"{tiger_duplicates} duplicate TIGER GEOID rows")
    if acs_duplicates:
        problems.append(f"{acs_duplicates} duplicate ACS GEOID rows")
    if unmatched_tiger:
        problems.append(f"{len(unmatched_tiger)} TIGER GEOIDs without ACS estimates")
    if unmatched_acs:
        problems.append(f"{len(unmatched_acs)} ACS GEOIDs without TIGER geometry")
    if missing_population:
        problems.append(f"{missing_population} missing ACS population estimates")
    if missing_geometry_count:
        problems.append(f"{missing_geometry_count} missing geometries")
    if missing_tract_name_count:
        problems.append(f"{missing_tract_name_count} missing tract names")
    if invalid_geometry_count:
        problems.append(f"{invalid_geometry_count} invalid geometries")
    if empty_geometry_count:
        problems.append(f"{empty_geometry_count} empty geometries")
    if missing_land_area_count:
        problems.append(f"{missing_land_area_count} missing land area values")
    if negative_land_area_count:
        problems.append(f"{negative_land_area_count} negative land area values")
    if len(matched) == 0:
        problems.append("no TIGER features matched ACS GEOIDs")
    if problems:
        raise DataQualityError(
            "Population join failed validation: " + "; ".join(problems) + ". "
            + json.dumps(asdict(report), sort_keys=True)
        )

    matched["population_estimate"] = matched["population_estimate"].astype("int64")
    matched["land_area_sq_km"] = (
        pd.to_numeric(matched["ALAND"], errors="coerce").astype(float) / 1_000_000
    )
    matched["population_density_per_sq_km"] = float("nan")
    valid_land = matched["land_area_sq_km"] > 0
    matched.loc[valid_land, "population_density_per_sq_km"] = (
        matched.loc[valid_land, "population_estimate"]
        / matched.loc[valid_land, "land_area_sq_km"]
    )
    return matched, report


def _write_geojson(tracts: gpd.GeoDataFrame, path: Path) -> None:
    output = tracts[[
        "GEOID", "NAME", "NAMELSAD", "population_estimate",
        "land_area_sq_km", "population_density_per_sq_km", "geometry",
    ]].to_crs(epsg=4326)
    feature_collection = json.loads(output.to_json(drop_id=True, na="null"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(feature_collection, ensure_ascii=False, allow_nan=False), encoding="utf-8"
    )


def build_population_dataset(
    *,
    tiger_path: Path = TIGER_ZIP_PATH,
    geojson_path: Path = POPULATION_GEOJSON_PATH,
    metadata_path: Path = POPULATION_METADATA_PATH,
    api_key: str | None = None,
    session: Any = requests,
) -> dict[str, Any]:
    """Fetch current source estimates, validate/join, and write processed files."""
    key = api_key or load_census_api_key()
    tiger_tracts = read_tiger_county(tiger_path)
    estimates = fetch_acs_tracts(key, session=session)
    county_total = fetch_acs_county_population(key, session=session)
    joined, quality = join_and_validate_population(tiger_tracts, estimates, county_total)

    _write_geojson(joined, geojson_path)
    total_land_area_sq_km = float(joined["land_area_sq_km"].sum())
    summary: dict[str, Any] = {
        "dataset": "Los Angeles County tract population estimates",
        "geography": "Census tracts, Los Angeles County, California",
        "state_fips": STATE_FIPS,
        "county_fips": COUNTY_FIPS,
        "population_variable": POPULATION_VARIABLE,
        "population_variable_description": "Total population estimate",
        "data_source": "2024 American Community Survey 5-Year Estimates",
        "data_vintage": "2020-2024 ACS 5-Year Estimates",
        "tiger_source": "2024 Census TIGER/Line California census tracts",
        "tiger_crs": "EPSG:4269",
        "output_crs": "EPSG:4326",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "tract_population_total": quality.tract_population_sum,
        "county_population_estimate": quality.county_population_estimate,
        "number_of_census_tracts": quality.matched_tracts,
        "total_land_area_sq_km": total_land_area_sq_km,
        "overall_population_density_per_sq_km": (
            quality.tract_population_sum / total_land_area_sq_km
            if total_land_area_sq_km > 0 else None
        ),
        "county_total_matches_tract_sum": quality.county_total_matches_tract_sum,
        "county_total_difference": (
            quality.tract_population_sum - quality.county_population_estimate
        ),
        "quality": asdict(quality),
        "geojson_file": geojson_path.name,
        "sources": {
            "acs_api": CENSUS_API_URL,
            "tiger_line": "https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.2024.html",
        },
        "limitations": [
            "ACS values are estimates for the 2020-2024 five-year reporting period, not real-time counts.",
            "Land area is TIGER/Line ALAND converted from square meters to square kilometers.",
            "Population density uses tract population divided by land area; zero-land-area tracts have null density.",
        ],
    }
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
    )
    return summary


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        summary = build_population_dataset()
    except PopulationIngestionError as exc:
        LOGGER.error("Population ingestion failed: %s", exc)
        return 1
    LOGGER.info(
        "Population layer written: matched=%s unmatched_tiger=%s unmatched_acs=%s population=%s",
        summary["quality"]["matched_tracts"],
        summary["quality"]["unmatched_tiger_geoid_count"],
        summary["quality"]["unmatched_acs_geoid_count"],
        summary["tract_population_total"],
    )
    LOGGER.info("GeoJSON: %s", POPULATION_GEOJSON_PATH)
    LOGGER.info("Metadata: %s", POPULATION_METADATA_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
