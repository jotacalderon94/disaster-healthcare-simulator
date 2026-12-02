"""Validate USGS ShakeMap grids and precompute LA County exposure results.

Run from ``backend`` with ``python -m app.earthquake_ingestion``. The API only
serves the resulting compact JSON artifacts; it never parses the source grids.
"""

from __future__ import annotations

import csv
import json
import logging
import math
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import mapping

from app.exposure_model import AREA_CRS, ExposureModelError, calculate_area_weighted_exposure

LOGGER = logging.getLogger("earthquake_ingestion")
ROOT_DIR = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT_DIR / "data" / "raw"
SHAKEMAP_DIR = RAW_DIR / "shakemaps"
CATALOG_PATH = RAW_DIR / "usgs_earthquake_catalog.csv"
POPULATION_PATH = ROOT_DIR / "data" / "processed" / "la_county_acs2024_population.geojson"
HOSPITAL_PATH = ROOT_DIR / "data" / "processed" / "la_county_hospitals_2025.geojson"
PROCESSED_DIR = ROOT_DIR / "data" / "processed" / "earthquake_exposure"
SCENARIO_INDEX_PATH = ROOT_DIR / "data" / "processed" / "earthquake_scenarios.json"
SHAKEMAP_NAMESPACE = "http://earthquake.usgs.gov/eqcenter/shakemap"
NAMESPACE = {"sm": SHAKEMAP_NAMESPACE}
TARGET_CRS = AREA_CRS
GEOJSON_CRS = "EPSG:4326"
ZONE_SIMPLIFY_METERS = 100.0
GRID_TOLERANCE_DEGREES = 0.00015

SUPPORTED_EVENTS: dict[str, dict[str, str]] = {
    "ci3144585": {"display_name": "Northridge", "directory": "ci3144585"},
    "ci14383980": {"display_name": "Chino Hills", "directory": "ci14383980"},
    "ci39645386": {"display_name": "Ojai", "directory": "ci39645386"},
}

INTENSITY_CLASSES: list[dict[str, Any]] = [
    {"id": "mmi_below_4_5", "label": "Below 4.5", "lower_bound": None, "upper_bound": 4.5, "color": "#dce8f4"},
    {"id": "mmi_4_5_to_5_5", "label": "4.5 to below 5.5", "lower_bound": 4.5, "upper_bound": 5.5, "color": "#b7e3dc"},
    {"id": "mmi_5_5_to_6_5", "label": "5.5 to below 6.5", "lower_bound": 5.5, "upper_bound": 6.5, "color": "#ffe89a"},
    {"id": "mmi_6_5_to_7_5", "label": "6.5 to below 7.5", "lower_bound": 6.5, "upper_bound": 7.5, "color": "#f8b36c"},
    {"id": "mmi_7_5_to_8_5", "label": "7.5 to below 8.5", "lower_bound": 7.5, "upper_bound": 8.5, "color": "#e87559"},
    {"id": "mmi_8_5_and_above", "label": "8.5 and above", "lower_bound": 8.5, "upper_bound": None, "color": "#9d3f52"},
]


class EarthquakeDataError(RuntimeError):
    """Raised when source earthquake data cannot be safely normalized."""


@dataclass(frozen=True)
class ShakeMapGrid:
    event_attributes: dict[str, str]
    root_attributes: dict[str, str]
    grid_specification: dict[str, str]
    field_definitions: tuple[dict[str, Any], ...]
    longitude: np.ndarray
    latitude: np.ndarray
    values: np.ndarray
    value_field_name: str
    value_field_index: int
    longitude_spacing: float
    latitude_spacing: float
    missing_value_count: int

    @property
    def value_grid(self) -> np.ndarray:
        return self.values.reshape(self.latitude.shape[0], self.longitude.shape[1])


def classify_mmi(value: float | None) -> int | None:
    """Map continuous MMI to the requested mutually exclusive bin index."""
    if value is None or not math.isfinite(float(value)):
        return None
    value = float(value)
    for index, definition in enumerate(INTENSITY_CLASSES):
        upper = definition["upper_bound"]
        if upper is None or value < upper:
            return index
    raise AssertionError("All finite MMI values should belong to a bin.")


def parse_shakemap_grid(path: Path, *, value_field: str = "MMI") -> ShakeMapGrid:
    """Parse and validate a ShakeMap XML grid, locating fields by metadata name."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise EarthquakeDataError(f"Cannot parse ShakeMap XML {path.name}: {exc}") from None
    if root.tag != f"{{{SHAKEMAP_NAMESPACE}}}shakemap_grid":
        raise EarthquakeDataError(f"Unexpected ShakeMap root element in {path.name}.")
    event = root.find("sm:event", NAMESPACE)
    specification = root.find("sm:grid_specification", NAMESPACE)
    data_node = root.find("sm:grid_data", NAMESPACE)
    field_nodes = root.findall("sm:grid_field", NAMESPACE)
    if event is None or specification is None or data_node is None or not field_nodes:
        raise EarthquakeDataError(f"Required event, grid specification, fields, or data are missing in {path.name}.")

    fields = sorted(
        ({"index": int(node.attrib["index"]), "name": node.attrib["name"], "units": node.attrib.get("units")}
         for node in field_nodes),
        key=lambda field: field["index"],
    )
    if [field["index"] for field in fields] != list(range(1, len(fields) + 1)):
        raise EarthquakeDataError(f"Grid field indices in {path.name} are not contiguous and one-based.")
    matches = [field for field in fields if field["name"].casefold() == value_field.casefold()]
    if len(matches) != 1:
        raise EarthquakeDataError(f"Expected exactly one {value_field} field in {path.name}; found {len(matches)}.")
    value_definition = matches[0]
    field_index = value_definition["index"] - 1

    try:
        nlon = int(specification.attrib["nlon"])
        nlat = int(specification.attrib["nlat"])
        lon_min = float(specification.attrib["lon_min"])
        lon_max = float(specification.attrib["lon_max"])
        lat_min = float(specification.attrib["lat_min"])
        lat_max = float(specification.attrib["lat_max"])
        nominal_lon = float(specification.attrib["nominal_lon_spacing"])
        nominal_lat = float(specification.attrib["nominal_lat_spacing"])
    except (KeyError, ValueError):
        raise EarthquakeDataError(f"Invalid grid dimensions or bounds in {path.name}.") from None
    if nlon < 2 or nlat < 2 or lon_max <= lon_min or lat_max <= lat_min:
        raise EarthquakeDataError(f"Invalid grid extent or dimensions in {path.name}.")

    token_count = nlat * nlon * len(fields)
    values = np.fromstring(data_node.text or "", sep=" ", dtype=np.float64)
    if values.size != token_count:
        raise EarthquakeDataError(
            f"Grid data in {path.name} has {values.size} numeric values; expected {token_count}."
        )
    matrix = values.reshape(nlat * nlon, len(fields))
    longitude_index = next((field["index"] - 1 for field in fields if field["name"].casefold() == "lon"), None)
    latitude_index = next((field["index"] - 1 for field in fields if field["name"].casefold() == "lat"), None)
    if longitude_index is None or latitude_index is None:
        raise EarthquakeDataError(f"Grid coordinate fields LON and LAT are missing from {path.name}.")
    longitude = matrix[:, longitude_index].reshape(nlat, nlon)
    latitude = matrix[:, latitude_index].reshape(nlat, nlon)
    value_grid = matrix[:, field_index].reshape(nlat, nlon).copy()
    if np.any(~np.isfinite(longitude)) or np.any(~np.isfinite(latitude)):
        raise EarthquakeDataError(f"Non-finite coordinates occur in {path.name}.")

    longitude_spacing = (lon_max - lon_min) / (nlon - 1)
    latitude_spacing = (lat_max - lat_min) / (nlat - 1)
    expected_lons = np.linspace(lon_min, lon_max, nlon)
    expected_lats = np.linspace(lat_max, lat_min, nlat)
    coordinate_valid = (
        np.allclose(longitude, np.broadcast_to(expected_lons, longitude.shape), rtol=0, atol=GRID_TOLERANCE_DEGREES)
        and np.allclose(latitude, np.broadcast_to(expected_lats[:, None], latitude.shape), rtol=0, atol=GRID_TOLERANCE_DEGREES)
        and abs(longitude_spacing - nominal_lon) <= GRID_TOLERANCE_DEGREES
        and abs(latitude_spacing - nominal_lat) <= GRID_TOLERANCE_DEGREES
    )
    if not coordinate_valid:
        raise EarthquakeDataError(f"Grid coordinates do not match the declared regular grid in {path.name}.")

    # ShakeMap's observed files have no explicit nodata declaration. Treat
    # non-finite MMI values as missing; reject finite values outside a plausible
    # intensity range instead of silently classifying sentinel-like numbers.
    missing = ~np.isfinite(value_grid)
    finite_values = value_grid[~missing]
    if np.any((finite_values < 0) | (finite_values > 12)):
        raise EarthquakeDataError(f"Out-of-range {value_field} values occur in {path.name}.")
    value_grid[missing] = np.nan

    return ShakeMapGrid(
        event_attributes=dict(event.attrib),
        root_attributes=dict(root.attrib),
        grid_specification=dict(specification.attrib),
        field_definitions=tuple(fields),
        longitude=longitude,
        latitude=latitude,
        values=value_grid.ravel(),
        value_field_name=value_definition["name"],
        value_field_index=value_definition["index"],
        longitude_spacing=longitude_spacing,
        latitude_spacing=latitude_spacing,
        missing_value_count=int(missing.sum()),
    )


def _load_catalog(path: Path = CATALOG_PATH) -> dict[str, dict[str, str]]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as source:
            rows = list(csv.DictReader(source))
    except OSError as exc:
        raise EarthquakeDataError(f"Cannot read earthquake catalog: {exc}") from None
    required = {"id", "time", "place", "latitude", "longitude", "depth", "mag", "magType", "net"}
    if not rows or not required.issubset(rows[0]):
        raise EarthquakeDataError("USGS earthquake catalog is empty or missing required columns.")
    id_counts = Counter(row.get("id", "") for row in rows)
    duplicates = sorted(identifier for identifier, count in id_counts.items() if identifier and count > 1)
    if duplicates:
        raise EarthquakeDataError("Catalog contains duplicate event IDs: " + ", ".join(duplicates))
    return {row["id"]: row for row in rows}


def _event_id_variants(identifier: str, network: str) -> set[str]:
    variants = {identifier}
    prefix = network.casefold()
    if identifier.casefold().startswith(prefix):
        variants.add(identifier[len(network):])
    else:
        variants.add(prefix + identifier)
    return variants


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EarthquakeDataError(f"Cannot read {path.name}: {exc}") from None
    if not isinstance(data, dict):
        raise EarthquakeDataError(f"Expected a JSON object in {path.name}.")
    return data


def _coordinate_cell_geometries(grid: ShakeMapGrid, county_bounds: tuple[float, float, float, float]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Reconstruct non-overlapping cells using midpoints between actual nodes."""
    lon_min, lat_min, lon_max, lat_max = county_bounds
    dx = grid.longitude_spacing
    dy = grid.latitude_spacing
    longitude_nodes = grid.longitude[0, :]
    latitude_nodes = grid.latitude[:, 0]
    longitude_edges = np.empty(len(longitude_nodes) + 1, dtype=np.float64)
    longitude_edges[1:-1] = (longitude_nodes[:-1] + longitude_nodes[1:]) / 2
    longitude_edges[0] = longitude_nodes[0] - (longitude_nodes[1] - longitude_nodes[0]) / 2
    longitude_edges[-1] = longitude_nodes[-1] + (longitude_nodes[-1] - longitude_nodes[-2]) / 2
    latitude_edges = np.empty(len(latitude_nodes) + 1, dtype=np.float64)
    latitude_edges[1:-1] = (latitude_nodes[:-1] + latitude_nodes[1:]) / 2
    latitude_edges[0] = latitude_nodes[0] + (latitude_nodes[0] - latitude_nodes[1]) / 2
    latitude_edges[-1] = latitude_nodes[-1] - (latitude_nodes[-2] - latitude_nodes[-1]) / 2
    candidate_mask = (
        (grid.longitude >= lon_min - dx / 2)
        & (grid.longitude <= lon_max + dx / 2)
        & (grid.latitude >= lat_min - dy / 2)
        & (grid.latitude <= lat_max + dy / 2)
        & np.isfinite(grid.value_grid)
    )
    rows, columns = np.nonzero(candidate_mask)
    if not len(rows):
        raise EarthquakeDataError("ShakeMap has no valid grid cells intersecting the LA County bounds.")
    cells = shapely.box(
        longitude_edges[columns],
        np.minimum(latitude_edges[rows], latitude_edges[rows + 1]),
        longitude_edges[columns + 1],
        np.maximum(latitude_edges[rows], latitude_edges[rows + 1]),
    )
    values = grid.value_grid[rows, columns]
    class_ids = np.asarray([classify_mmi(value) for value in values], dtype=np.int16)
    return cells, class_ids, values


def _read_supplementary_metadata(
    event_directory: Path,
    expected_event_id: str,
    shake_event: dict[str, str],
    warnings: list[str],
) -> dict[str, Any]:
    contour = _load_json(event_directory / "intens_cont.json")
    contour_meta = contour.get("metadata", {})
    contour_types = sorted({feature.get("geometry", {}).get("type", "unknown") for feature in contour.get("features", [])})
    if contour_types != ["MultiLineString"]:
        warnings.append(f"Contour geometry types are {contour_types}; contours are not used as filled exposure zones.")
    contour_event_id = str(contour_meta.get("eventid", ""))
    if contour_event_id and expected_event_id not in _event_id_variants(contour_event_id, expected_event_id[:2]):
        warnings.append(f"Contour metadata event ID {contour_event_id!r} differs from catalog event ID {expected_event_id!r}.")
    for source_name, source_meta in (("contour", contour_meta),):
        for source_key, shake_key in (("latitude", "lat"), ("longitude", "lon")):
            if source_key in source_meta and abs(float(source_meta[source_key]) - float(shake_event[shake_key])) > 0.0002:
                warnings.append(f"{source_name.title()} {source_key} differs from the ShakeMap event epicenter.")

    rupture = _load_json(event_directory / "fault_rupture.json")
    rupture_meta = rupture.get("metadata", {})
    rupture_event_id = str(rupture_meta.get("id", ""))
    if rupture_event_id and expected_event_id not in _event_id_variants(rupture_event_id, expected_event_id[:2]):
        warnings.append(f"Rupture metadata event ID {rupture_event_id!r} differs from catalog event ID {expected_event_id!r}.")
    for source_key, shake_key in (("lat", "lat"), ("lon", "lon")):
        if source_key in rupture_meta and abs(float(rupture_meta[source_key]) - float(shake_event[shake_key])) > 0.0002:
            warnings.append(f"Fault rupture {source_key} differs from the ShakeMap event epicenter.")
    supplemental = _load_json(event_directory / "suplementalinf.json")

    shape_archive = event_directory / "shape.zip"
    try:
        with ZipFile(shape_archive) as archive:
            names = archive.namelist()
    except OSError as exc:
        raise EarthquakeDataError(f"Cannot inspect {shape_archive.name}: {exc}") from None
    shape_layers = sorted(name[:-4] for name in names if name.endswith(".shp"))
    return {
        "contour_geometry_types": contour_types,
        "contour_feature_count": len(contour.get("features", [])),
        "contour_event_id": contour_event_id,
        "contours_used_for_exposure": False,
        "rupture_event_id": rupture_event_id,
        "rupture_feature_count": len(rupture.get("features", [])),
        "supplemental_filename": "suplementalinf.json",
        "supplemental_top_level_keys": sorted(supplemental),
        "shapefile_layers": shape_layers,
        "shapefile_archive_filename": "shape.zip",
        "shapefile_geometry_types": "Polygon/MultiPolygon by sampled MI/PGA/PGV layers; contours in intens_cont.json are line geometries",
    }


def _source_discrepancies(catalog: dict[str, str], grid: ShakeMapGrid, event_id: str) -> list[str]:
    event = grid.event_attributes
    warnings: list[str] = []
    shake_id = event.get("event_id", "")
    network = catalog.get("net", event_id[:2])
    if shake_id not in _event_id_variants(event_id, network):
        raise EarthquakeDataError(
            f"ShakeMap event ID {shake_id!r} does not normalize to catalog ID {event_id!r}."
        )
    elif shake_id != event_id:
        warnings.append(f"ShakeMap stores the event ID as {shake_id!r}; catalog ID {event_id!r} includes the network prefix.")

    try:
        catalog_time = datetime.fromisoformat(catalog["time"].replace("Z", "+00:00"))
        shakemap_time = datetime.fromisoformat(event["event_timestamp"].replace("Z", "+00:00"))
        if catalog_time.tzinfo is None:
            catalog_time = catalog_time.replace(tzinfo=timezone.utc)
        if shakemap_time.tzinfo is None:
            shakemap_time = shakemap_time.replace(tzinfo=timezone.utc)
        delta_seconds = abs((catalog_time - shakemap_time).total_seconds())
        if delta_seconds > 5:
            warnings.append(f"Catalog and ShakeMap event times differ by {delta_seconds:.2f} seconds.")
    except (KeyError, ValueError):
        warnings.append("Catalog or ShakeMap event timestamp could not be compared.")
    for catalog_name, shake_name, tolerance, label in (
        ("mag", "magnitude", 0.11, "magnitude"),
        ("depth", "depth", 0.1, "depth"),
        ("latitude", "lat", 0.0002, "latitude"),
        ("longitude", "lon", 0.0002, "longitude"),
    ):
        try:
            delta = abs(float(catalog[catalog_name]) - float(event[shake_name]))
        except (KeyError, ValueError):
            warnings.append(f"Catalog or ShakeMap {label} could not be compared.")
            continue
        if delta > tolerance:
            warnings.append(f"Catalog and ShakeMap {label} differ by {delta:g}, exceeding rounding tolerance {tolerance:g}.")
        elif delta > 0:
            warnings.append(f"Catalog and ShakeMap {label} differ by {delta:g}; both reported values are preserved.")
    if catalog.get("place", "").casefold() != event.get("event_description", "").casefold():
        warnings.append("Catalog place text and ShakeMap event description differ; both descriptions are preserved.")
    return warnings


def _build_impact_zone_features(
    projected_cells: np.ndarray,
    class_ids: np.ndarray,
    county_geometry: shapely.Geometry,
) -> dict[str, Any]:
    features: list[dict[str, Any]] = []
    for class_index, definition in enumerate(INTENSITY_CLASSES):
        selected_cells = projected_cells[class_ids == class_index]
        if not len(selected_cells):
            continue
        zone_geometry = shapely.union_all(selected_cells).intersection(county_geometry)
        if zone_geometry.is_empty:
            continue
        simplified = shapely.simplify(zone_geometry, ZONE_SIMPLIFY_METERS, preserve_topology=True)
        geographic = gpd.GeoSeries([simplified], crs=TARGET_CRS).to_crs(GEOJSON_CRS).iloc[0]
        features.append({
            "type": "Feature",
            "id": definition["id"],
            "geometry": mapping(geographic),
            "properties": definition,
        })
    return {"type": "FeatureCollection", "features": features}


def _bilinear_sample(grid: ShakeMapGrid, longitude: float, latitude: float) -> tuple[float | None, bool]:
    """Bilinearly interpolate four neighboring grid nodes; report cell coverage."""
    lon_nodes = grid.longitude[0, :]
    lat_nodes_desc = grid.latitude[:, 0]
    lon_half_west = (lon_nodes[1] - lon_nodes[0]) / 2
    lon_half_east = (lon_nodes[-1] - lon_nodes[-2]) / 2
    lat_half_north = (lat_nodes_desc[0] - lat_nodes_desc[1]) / 2
    lat_half_south = (lat_nodes_desc[-2] - lat_nodes_desc[-1]) / 2
    covered = (
        lon_nodes[0] - lon_half_west <= longitude <= lon_nodes[-1] + lon_half_east
        and lat_nodes_desc[-1] - lat_half_south <= latitude <= lat_nodes_desc[0] + lat_half_north
    )
    if not covered:
        return None, False

    column1 = int(np.searchsorted(lon_nodes, longitude, side="right"))
    column1 = min(max(column1, 1), len(lon_nodes) - 1)
    column0 = column1 - 1
    x_denominator = lon_nodes[column1] - lon_nodes[column0]
    x_fraction = min(max((longitude - lon_nodes[column0]) / x_denominator, 0.0), 1.0)

    lat_nodes_asc = lat_nodes_desc[::-1]
    row1_ascending = int(np.searchsorted(lat_nodes_asc, latitude, side="right"))
    row1_ascending = min(max(row1_ascending, 1), len(lat_nodes_asc) - 1)
    row0_ascending = row1_ascending - 1
    row0 = len(lat_nodes_desc) - 1 - row1_ascending
    row1 = len(lat_nodes_desc) - 1 - row0_ascending
    y_denominator = lat_nodes_desc[row0] - lat_nodes_desc[row1]
    y_fraction = min(max((lat_nodes_desc[row0] - latitude) / y_denominator, 0.0), 1.0)
    values = grid.value_grid
    corners = np.asarray([
        values[row0, column0], values[row0, column0 + 1],
        values[row0 + 1, column0], values[row0 + 1, column0 + 1],
    ], dtype=np.float64)
    if np.any(~np.isfinite(corners)):
        return None, True
    top = corners[0] * (1 - x_fraction) + corners[1] * x_fraction
    bottom = corners[2] * (1 - x_fraction) + corners[3] * x_fraction
    return float(top * (1 - y_fraction) + bottom * y_fraction), True


def _hospital_exposure(
    grid: ShakeMapGrid,
    hospitals: gpd.GeoDataFrame,
    uncertainty_grid: ShakeMapGrid | None,
) -> dict[str, Any]:
    by_class = {
        definition["id"]: {"hospital_count": 0, "ed_level_reported_count": 0, "total_licensed_beds": 0.0, "general_acute_care_licensed_beds": 0.0, "intensive_care_licensed_beds": 0.0,
                           "known_total_licensed_bed_count": 0, "known_general_acute_care_bed_count": 0, "known_intensive_care_bed_count": 0}
        for definition in INTENSITY_CLASSES
    }
    outside_count = 0
    records_out: list[dict[str, Any]] = []

    for _, row in hospitals.iterrows():
        props = row.to_dict()
        longitude = float(row.geometry.x)
        latitude = float(row.geometry.y)
        mmi, covered = _bilinear_sample(grid, longitude, latitude)
        class_index = classify_mmi(mmi)
        uncertainty = None
        if uncertainty_grid is not None and covered:
            uncertainty, _ = _bilinear_sample(uncertainty_grid, longitude, latitude)
        if not covered or mmi is None:
            outside_count += 1
        elif class_index is not None:
            definition = INTENSITY_CLASSES[class_index]
            summary = by_class[definition["id"]]
            summary["hospital_count"] += 1
            ed_level = props.get("emergency_department_level_dec_31")
            if ed_level is not None and not pd.isna(ed_level) and str(ed_level).strip():
                summary["ed_level_reported_count"] += 1
            for source_key, target_key, count_key in (
                ("total_licensed_beds", "total_licensed_beds", "known_total_licensed_bed_count"),
                ("general_acute_care_licensed_beds", "general_acute_care_licensed_beds", "known_general_acute_care_bed_count"),
                ("intensive_care_licensed_beds", "intensive_care_licensed_beds", "known_intensive_care_bed_count"),
            ):
                value = props.get(source_key)
                if value is not None and not pd.isna(value) and np.isfinite(float(value)):
                    summary[target_key] += float(value)
                    summary[count_key] += 1
        else:
            definition = None
        records_out.append({
            "facility_id": str(props["facility_id"]),
            "hospital_name": _json_optional(props.get("hospital_name")),
            "longitude": longitude,
            "latitude": latitude,
            "estimated_mmi": mmi,
            "estimated_mmi_stddev": uncertainty,
            "intensity_class": INTENSITY_CLASSES[class_index]["id"] if class_index is not None else None,
            "intensity_label": INTENSITY_CLASSES[class_index]["label"] if class_index is not None else None,
            "within_valid_shakemap_coverage": bool(covered and mmi is not None),
            "emergency_department_level_dec_31": _json_optional(props.get("emergency_department_level_dec_31")),
            "emergency_receiving_eligible": bool(props.get("emergency_receiving_eligible", False)),
            "total_licensed_beds": _json_optional(props.get("total_licensed_beds")),
            "general_acute_care_licensed_beds": _json_optional(props.get("general_acute_care_licensed_beds")),
            "intensive_care_licensed_beds": _json_optional(props.get("intensive_care_licensed_beds")),
        })

    return {
        "hospital_count": len(records_out),
        "by_intensity": [
            {"id": definition["id"], "label": definition["label"], **by_class[definition["id"]]}
            for definition in INTENSITY_CLASSES
        ],
        "outside_valid_shakemap_coverage_count": outside_count,
        "facilities": records_out,
    }


def _json_optional(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (int, float, np.number)):
        number = float(value)
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    return value


def _compare_uncertainty_grid(grid: ShakeMapGrid, uncertainty_path: Path, warnings: list[str]) -> tuple[ShakeMapGrid | None, dict[str, Any]]:
    if not uncertainty_path.is_file():
        warnings.append("No ShakeMap uncertainty grid file is available.")
        return None, {"available": False, "field": None, "units": None}
    uncertainty = parse_shakemap_grid(uncertainty_path, value_field="STDMMI")
    for key in ("event_id", "shakemap_id", "shakemap_version"):
        if grid.root_attributes.get(key) != uncertainty.root_attributes.get(key):
            warnings.append(f"Uncertainty grid {key} differs from the intensity grid.")
    if grid.value_grid.shape != uncertainty.value_grid.shape or not (
        np.allclose(grid.longitude, uncertainty.longitude, rtol=0, atol=1e-8)
        and np.allclose(grid.latitude, uncertainty.latitude, rtol=0, atol=1e-8)
    ):
        raise EarthquakeDataError("Uncertainty grid coordinates do not align with the MMI grid.")
    uncertainty_field = next(field for field in uncertainty.field_definitions if field["name"].casefold() == "stdmmi")
    return uncertainty, {
        "available": True,
        "field": uncertainty_field["name"],
        "units": uncertainty_field["units"],
        "valid_sample_count": int(np.isfinite(uncertainty.value_grid).sum()),
        "missing_sample_count": uncertainty.missing_value_count,
        "minimum": float(np.nanmin(uncertainty.value_grid)),
        "maximum": float(np.nanmax(uncertainty.value_grid)),
        "other_fields": [field for field in uncertainty.field_definitions if field["name"].casefold() not in {"lon", "lat", "stdmmi"}],
    }


def _build_one_scenario(
    event_id: str,
    catalog_row: dict[str, str],
    population: gpd.GeoDataFrame,
    hospitals: gpd.GeoDataFrame,
) -> tuple[dict[str, Any], dict[str, Any]]:
    start_time = time.perf_counter()
    event_directory = SHAKEMAP_DIR / SUPPORTED_EVENTS[event_id]["directory"]
    grid = parse_shakemap_grid(event_directory / "grid.xml", value_field="MMI")
    warnings = _source_discrepancies(catalog_row, grid, event_id)
    if grid.missing_value_count:
        warnings.append(f"{grid.missing_value_count} grid MMI samples are missing and treated as uncovered.")
    supplemental_info = _read_supplementary_metadata(event_directory, event_id, grid.event_attributes, warnings)
    uncertainty_grid, uncertainty_summary = _compare_uncertainty_grid(
        grid, event_directory / "uncertainty_grid.xml", warnings
    )
    county_geometry = shapely.union_all(population.geometry.array)
    if not county_geometry.is_valid:
        county_geometry = shapely.make_valid(county_geometry)
    projected_county = gpd.GeoSeries([county_geometry], crs=population.crs).to_crs(TARGET_CRS).iloc[0]
    candidate_cells, class_ids, candidate_mmi = _coordinate_cell_geometries(grid, population.total_bounds)
    projected_cells = gpd.GeoSeries(candidate_cells, crs=GEOJSON_CRS).to_crs(TARGET_CRS).array
    intersects_county = shapely.intersects(projected_cells, projected_county)
    projected_cells = projected_cells[intersects_county]
    class_ids = class_ids[intersects_county]
    candidate_mmi = candidate_mmi[intersects_county]
    if not len(projected_cells):
        raise EarthquakeDataError(f"ShakeMap {event_id} has no valid cells intersecting Los Angeles County.")

    population_projected = population.to_crs(TARGET_CRS)
    exposure = calculate_area_weighted_exposure(
        population_projected,
        projected_cells,
        class_ids,
        INTENSITY_CLASSES,
    )
    total_tract_area = float(population_projected.geometry.area.sum())
    covered_area = sum(item["area_sq_km"] for item in exposure["population_by_intensity"]) * 1_000_000
    county_area = total_tract_area
    area_tolerance = max(county_area * 1e-9, 1e-4)
    if county_area - covered_area <= area_tolerance:
        covered_area = county_area
    uncovered_area = max(county_area - covered_area, 0.0)
    coverage = {
        "county_area_sq_km": county_area / 1_000_000,
        "covered_area_sq_km": covered_area / 1_000_000,
        "uncovered_area_sq_km": uncovered_area / 1_000_000,
        "covered_area_percent": covered_area / county_area * 100 if county_area else 0.0,
        "covered_tract_count": sum(result["coverage_fraction"] not in (None, 0) for result in exposure["tract_results"]),
        "partially_covered_tract_count": sum(
            result["coverage_fraction"] is not None and 0 < result["coverage_fraction"] < 1 - 1e-8
            for result in exposure["tract_results"]
        ),
        "uncovered_tract_count": sum(result["coverage_fraction"] == 0 for result in exposure["tract_results"]),
        "hospital_count_within_coverage": 0,
    }
    population_exposure = dict(exposure)

    hospital_exposure = _hospital_exposure(grid, hospitals, uncertainty_grid)
    coverage["hospital_count_within_coverage"] = (
        hospital_exposure["hospital_count"] - hospital_exposure["outside_valid_shakemap_coverage_count"]
    )
    impact_zones = _build_impact_zone_features(projected_cells, class_ids, projected_county)

    event_timestamp = catalog_row["time"]
    catalog_time = datetime.fromisoformat(event_timestamp.replace("Z", "+00:00"))
    shapemap_event = grid.event_attributes
    event_metadata = {
        "event_id": event_id,
        "name": SUPPORTED_EVENTS[event_id]["display_name"],
        "catalog_place": catalog_row["place"],
        "shakemap_description": shapemap_event.get("event_description"),
        "event_timestamp": catalog_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "magnitude": float(catalog_row["mag"]),
        "magnitude_type": catalog_row["magType"],
        "depth_km": float(catalog_row["depth"]),
        "epicenter": {"longitude": float(catalog_row["longitude"]), "latitude": float(catalog_row["latitude"])},
        "catalog_source": "USGS earthquake catalog snapshot in data/raw/usgs_earthquake_catalog.csv",
        "shakemap": {
            "event_id_as_reported": grid.root_attributes.get("event_id"),
            "reported_event_attributes": shapemap_event,
            "shake_map_id": grid.root_attributes.get("shakemap_id"),
            "version": grid.root_attributes.get("shakemap_version"),
            "contributor": grid.root_attributes.get("shakemap_originator"),
            "code_version": grid.root_attributes.get("code_version"),
            "process_timestamp": grid.root_attributes.get("process_timestamp"),
            "status": grid.root_attributes.get("map_status"),
            "mmi_field": grid.value_field_name,
            "mmi_field_index_one_based": grid.value_field_index,
            "grid_rows": int(grid.value_grid.shape[0]),
            "grid_columns": int(grid.value_grid.shape[1]),
            "grid_sample_count": int(grid.value_grid.size),
            "valid_mmi_sample_count": int(np.isfinite(grid.value_grid).sum()),
            "missing_mmi_sample_count": grid.missing_value_count,
            "nominal_spacing_degrees": {
                "longitude": float(grid.grid_specification["nominal_lon_spacing"]),
                "latitude": float(grid.grid_specification["nominal_lat_spacing"]),
            },
            "observed_spacing_degrees": {"longitude": grid.longitude_spacing, "latitude": grid.latitude_spacing},
            "node_bounds": {
                "longitude_min": float(grid.grid_specification["lon_min"]),
                "latitude_min": float(grid.grid_specification["lat_min"]),
                "longitude_max": float(grid.grid_specification["lon_max"]),
                "latitude_max": float(grid.grid_specification["lat_max"]),
            },
            "reconstructed_cell_bounds": {
                "longitude_min": float(grid.grid_specification["lon_min"]) - grid.longitude_spacing / 2,
                "latitude_min": float(grid.grid_specification["lat_min"]) - grid.latitude_spacing / 2,
                "longitude_max": float(grid.grid_specification["lon_max"]) + grid.longitude_spacing / 2,
                "latitude_max": float(grid.grid_specification["lat_max"]) + grid.latitude_spacing / 2,
            },
            "field_definitions": list(grid.field_definitions),
            "uncertainty": uncertainty_summary,
            "uncertainty_grid_sampled_for_hospitals": uncertainty_grid is not None,
        },
        "supplementary_sources": supplemental_info,
    }
    result = {
        "schema_version": 1,
        "hazard_type": "earthquake",
        "event": event_metadata,
        "model_configuration": {
            "population_method": "Areal-weighted interpolation using mutually exclusive reconstructed ShakeMap grid cells.",
            "population_formula": "tract population estimate * (tract-cell intersection area / full tract geometry area)",
            "area_crs": TARGET_CRS,
            "tract_geometry_basis": "Full Census TIGER tract polygon; the provided processed dataset has ALAND area but no land-only geometry. Numerator and denominator both use full projected geometry area.",
            "mmi_classification": "Continuous MMI classified using rounded-value bins; these are not medical injury thresholds.",
            "intensity_classes": INTENSITY_CLASSES,
            "hospital_sampling": "Bilinear interpolation from the four surrounding regular-grid MMI nodes; edge points use the nearest edge interval without extrapolating beyond half a grid cell.",
            "grid_cell_reconstruction": "Each regular longitude/latitude grid sample is treated as the center of a rectangular cell extending half the observed spacing in each direction.",
            "population_distribution_assumption": "Uniform population distribution within each tract polygon.",
            "population_interpretation": "Estimated residential population exposure, not real-time human locations, injuries, casualties, or evacuation counts.",
            "hospital_interpretation": "Geographic shaking exposure only; no damage, closure, staffed capacity, or capacity reduction is inferred.",
            "outside_coverage": "Population in tract area not covered by valid reconstructed grid cells is reported separately, not classified as low intensity.",
            "disaster_specific_processing": "MMI classes are derived from the ShakeMap XML grid; contour lines and polygon shapefile products are not used for exposure calculations.",
        },
        "population_exposure": population_exposure,
        "hospital_exposure": hospital_exposure,
        "impact_zones": impact_zones,
        "coverage": coverage,
        "data_quality_warnings": warnings,
        "source_attribution": [
            "USGS earthquake catalog snapshot supplied in data/raw/usgs_earthquake_catalog.csv",
            "USGS ShakeMap grid and uncertainty products supplied under data/raw/shakemaps/",
            "2020-2024 ACS 5-Year Estimates and 2024 TIGER/Line Los Angeles County tract boundaries",
            "California HCAI Final 2025 Hospital Annual Utilization Database",
        ],
        "processing_seconds": 0.0,
    }
    result["processing_seconds"] = time.perf_counter() - start_time
    scenario_listing = {
        "event_id": event_id,
        "name": event_metadata["name"],
        "event_timestamp": event_metadata["event_timestamp"],
        "magnitude": event_metadata["magnitude"],
        "magnitude_type": event_metadata["magnitude_type"],
        "depth_km": event_metadata["depth_km"],
        "epicenter": event_metadata["epicenter"],
        "shakemap_version": grid.root_attributes.get("shakemap_version"),
        "grid_resolution_degrees": grid.longitude_spacing,
        "coverage_percent": coverage["covered_area_percent"],
        "data_quality_warnings": warnings,
        "processing_seconds": result["processing_seconds"],
    }
    return result, scenario_listing


def build_earthquake_datasets() -> dict[str, Any]:
    """Build the scenario index and all three precomputed exposure artifacts."""
    pipeline_started = time.perf_counter()
    for source in (CATALOG_PATH, POPULATION_PATH, HOSPITAL_PATH):
        if not source.is_file():
            raise EarthquakeDataError(f"Required local source data is missing: {source}")
    catalog = _load_catalog()
    try:
        population = gpd.read_file(POPULATION_PATH)
        hospitals = gpd.read_file(HOSPITAL_PATH)
    except Exception as exc:
        raise EarthquakeDataError(f"Cannot load processed population or hospital GeoJSON: {exc}") from None
    if population.crs is None or hospitals.crs is None:
        raise EarthquakeDataError("Population and hospital datasets must declare a coordinate reference system.")
    if not {"GEOID", "population_estimate"}.issubset(population.columns):
        raise EarthquakeDataError("Population GeoJSON lacks GEOID or population_estimate.")
    if not {"facility_id", "longitude", "latitude"}.issubset(hospitals.columns):
        raise EarthquakeDataError("Hospital GeoJSON lacks required facility identifiers or coordinates.")
    if population["GEOID"].astype(str).duplicated().any():
        raise EarthquakeDataError("Population GeoJSON contains duplicate tract GEOIDs.")
    if hospitals["facility_id"].astype(str).duplicated().any():
        raise EarthquakeDataError("Hospital GeoJSON contains duplicate facility identifiers.")

    scenario_list: list[dict[str, Any]] = []
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    for event_id in SUPPORTED_EVENTS:
        if event_id not in catalog:
            raise EarthquakeDataError(f"Supported event {event_id} is missing from the earthquake catalog.")
        LOGGER.info("Building exposure for %s (%s)", SUPPORTED_EVENTS[event_id]["display_name"], event_id)
        result, listing = _build_one_scenario(event_id, catalog[event_id], population, hospitals)
        artifact_path = PROCESSED_DIR / f"{event_id}.json"
        artifact_path.write_text(
            json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
            encoding="utf-8",
        )
        listing["artifact_path"] = str(artifact_path.relative_to(ROOT_DIR)).replace("\\", "/")
        listing["artifact_size_bytes"] = artifact_path.stat().st_size
        scenario_list.append(listing)
        LOGGER.info(
            "%s complete in %.2fs; coverage %.2f%%; API artifact %.1f KB",
            event_id, result["processing_seconds"], result["coverage"]["covered_area_percent"], artifact_path.stat().st_size / 1024,
        )

    index = {
        "dataset": "Supported historical Los Angeles County earthquake exposure scenarios",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_pipeline_seconds": 0.0,
        "source_catalog": CATALOG_PATH.name,
        "supported_scenarios": scenario_list,
        "source_attribution": "USGS earthquake catalog and USGS ShakeMap products; see docs/earthquake-data.md.",
    }
    index["total_pipeline_seconds"] = time.perf_counter() - pipeline_started
    SCENARIO_INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
    return index


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        index = build_earthquake_datasets()
    except (EarthquakeDataError, ExposureModelError) as exc:
        LOGGER.error("Earthquake ingestion failed: %s", exc)
        return 1
    LOGGER.info("Wrote %s scenarios to %s", len(index["supported_scenarios"]), SCENARIO_INDEX_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
