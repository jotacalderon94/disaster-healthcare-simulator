"""Offline OSM road-network and tract-to-hospital accessibility preprocessing.

The network download is an explicit, cache-backed OSMnx operation. Routing and
artifact construction can be repeated from the saved local GraphML without
making API-time or network requests.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import osmnx as ox
from pyproj import Transformer
from shapely.geometry import Point
from shapely.ops import unary_union

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
POPULATION_PATH = ROOT / "data" / "processed" / "la_county_acs2024_population.geojson"
HOSPITAL_PATH = ROOT / "data" / "processed" / "la_county_hospitals_2025.geojson"
RAW_DIR = ROOT / "data" / "raw" / "osm"
GRAPH_PATH = RAW_DIR / "la_county_drive_buffer_10000m.graphml"
CACHE_DIR = RAW_DIR / "cache"
OUTPUT_PATH = ROOT / "data" / "processed" / "la_county_hospital_accessibility_v1.json"
PROJECTED_CRS = "EPSG:3310"
COUNTY_BUFFER_METERS = 10_000
MAX_SNAP_DISTANCE_METERS = 2_000
OSM_ATTRIBUTION = "© OpenStreetMap contributors"
OSM_LICENSE = "Open Database License (ODbL) 1.0"


def _process_memory_bytes() -> tuple[int | None, int | None]:
    """Return current and peak Windows working set, or null off Windows."""
    if __import__("os").name != "nt":
        return None, None

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(ProcessMemoryCounters), ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    ok = psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    if not ok:
        return None, None
    return int(counters.WorkingSetSize), int(counters.PeakWorkingSetSize)


def load_processed_inputs(
    population_path: Path = POPULATION_PATH,
    hospital_path: Path = HOSPITAL_PATH,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Load and validate the existing WGS84 tract and hospital GeoJSON files."""
    tracts = gpd.read_file(population_path)
    hospitals = gpd.read_file(hospital_path)
    _validate_layer(tracts, "GEOID", "tracts")
    _validate_layer(hospitals, "facility_id", "hospitals")
    if tracts.crs is None or hospitals.crs is None:
        raise ValueError("Input GeoJSON must declare a coordinate reference system")
    if tracts.crs.to_epsg() != 4326 or hospitals.crs.to_epsg() != 4326:
        raise ValueError("Input tract and hospital layers must be EPSG:4326")
    if "population_estimate" not in tracts or tracts.population_estimate.isna().any():
        raise ValueError("Every tract must have a population_estimate")
    if any(not math.isfinite(float(value)) or float(value) < 0 for value in tracts.population_estimate):
        raise ValueError("Tract population estimates must be finite and nonnegative")
    if not set(tracts.geom_type).issubset({"Polygon", "MultiPolygon"}):
        raise ValueError("Tract geometries must be Polygon or MultiPolygon")
    if set(hospitals.geom_type) != {"Point"}:
        raise ValueError("Hospital geometries must be Points")
    return tracts, hospitals


def _validate_layer(layer: gpd.GeoDataFrame, identifier: str, label: str) -> None:
    if identifier not in layer:
        raise ValueError(f"{label} layer has no {identifier} field")
    if layer[identifier].isna().any() or layer[identifier].astype(str).duplicated().any():
        raise ValueError(f"{label} identifiers must be non-null and unique")
    if layer.geometry.isna().any() or layer.geometry.is_empty.any() or (~layer.geometry.is_valid).any():
        raise ValueError(f"{label} geometries must be non-empty and valid")


def county_download_geometry(
    tracts: gpd.GeoDataFrame,
    buffer_meters: float = COUNTY_BUFFER_METERS,
) -> gpd.GeoSeries:
    """Dissolve tract geometry, buffer in California Albers, then return WGS84."""
    if not math.isfinite(buffer_meters) or buffer_meters < 0:
        raise ValueError("buffer_meters must be finite and nonnegative")
    projected = tracts.to_crs(PROJECTED_CRS)
    county = unary_union(projected.geometry.tolist())
    buffered = gpd.GeoSeries([county.buffer(buffer_meters)], crs=PROJECTED_CRS).to_crs(4326)
    return buffered


def download_drive_graph(
    boundary_wgs84: gpd.GeoSeries,
    graph_path: Path = GRAPH_PATH,
    cache_dir: Path = CACHE_DIR,
) -> nx.MultiDiGraph:
    """Download one buffered LA County driving graph and persist it outside Git."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    graph_path.parent.mkdir(parents=True, exist_ok=True)
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(cache_dir)
    ox.settings.log_console = True
    ox.settings.requests_timeout = 90
    graph = ox.graph.graph_from_polygon(
        boundary_wgs84.iloc[0],
        network_type="drive",
        simplify=True,
        retain_all=True,
        truncate_by_edge=True,
    )
    if not isinstance(graph, nx.MultiDiGraph):
        raise TypeError("OSMnx did not return a directed multigraph")
    graph.graph["retrieval_date_utc"] = datetime.now(timezone.utc).isoformat()
    graph.graph["query_extent_wgs84"] = json.dumps([float(value) for value in boundary_wgs84.total_bounds])
    ox.io.save_graphml(graph, filepath=graph_path)
    return graph


def load_or_download_graph(
    graph_path: Path = GRAPH_PATH,
    cache_dir: Path = CACHE_DIR,
    download: bool = False,
    boundary_wgs84: gpd.GeoSeries | None = None,
) -> tuple[nx.MultiDiGraph, bool]:
    """Load ignored local GraphML or explicitly fetch a network when requested."""
    if graph_path.exists() and not download:
        graph = ox.io.load_graphml(filepath=graph_path)
        if not isinstance(graph, nx.MultiDiGraph) or not graph.is_directed():
            raise ValueError("Saved road graph must be a directed MultiDiGraph")
        return graph, False
    if not graph_path.exists() and not download:
        raise FileNotFoundError(f"Local road graph not found at {graph_path}; use --download to fetch it")
    if boundary_wgs84 is None:
        raise ValueError("A county boundary is required to download the road graph")
    return download_drive_graph(boundary_wgs84, graph_path, cache_dir), True


def prepare_routing_graph(graph: nx.MultiDiGraph) -> nx.MultiDiGraph:
    """Impute missing OSM speeds and calculate edge free-flow travel times."""
    if not graph.is_directed() or not graph.is_multigraph():
        raise ValueError("Routing graph must be a directed multigraph")
    prepared = ox.routing.add_edge_speeds(graph.copy())
    prepared = ox.routing.add_edge_travel_times(prepared)
    for _, _, _, data in prepared.edges(keys=True, data=True):
        seconds = data.get("travel_time")
        if seconds is None or not math.isfinite(float(seconds)) or float(seconds) < 0:
            raise ValueError("Every road edge must have a finite nonnegative travel_time")
    return prepared


def graph_node_index(graph: nx.MultiDiGraph) -> tuple[gpd.GeoDataFrame, Any]:
    """Build a projected Shapely spatial index without requiring SciPy or Rtree."""
    graph_crs = graph.graph.get("crs", "EPSG:4326")
    nodes = list(graph.nodes)
    points = [Point(float(graph.nodes[node]["x"]), float(graph.nodes[node]["y"])) for node in nodes]
    node_frame = gpd.GeoDataFrame({"node_id": nodes}, geometry=points, crs=graph_crs).to_crs(PROJECTED_CRS)
    return node_frame, node_frame.sindex


def _snap_point(
    point: Point,
    node_frame: gpd.GeoDataFrame,
    spatial_index: Any,
    maximum_distance_meters: float,
) -> dict[str, Any]:
    indices, distances = spatial_index.nearest(point, return_all=True, return_distance=True)
    distance_m = float(distances.min())
    nearest_indices = [
        int(index) for index, distance in zip(indices[1], distances, strict=True)
        if math.isclose(float(distance), distance_m, rel_tol=0.0, abs_tol=1e-9)
    ]
    # Equal-coordinate graph nodes can occur at grade-separated junctions.
    # Select a stable identifier so repeated preprocessing yields the same snap.
    index = min(nearest_indices, key=lambda value: str(node_frame.iloc[value].node_id))
    if distance_m > maximum_distance_meters:
        return {"node_id": None, "snap_distance_m": distance_m, "status": "excessive_snap_distance"}
    return {"node_id": node_frame.iloc[index].node_id, "snap_distance_m": distance_m, "status": "valid"}


def _valid_source_coordinates(point: Point, crs: Any) -> bool:
    if not math.isfinite(point.x) or not math.isfinite(point.y):
        return False
    if crs.is_geographic:
        return -180 <= point.x <= 180 and -90 <= point.y <= 90
    return True


def snap_origins_and_hospitals(
    tracts: gpd.GeoDataFrame,
    hospitals: gpd.GeoDataFrame,
    node_frame: gpd.GeoDataFrame,
    spatial_index: Any,
    maximum_distance_meters: float = MAX_SNAP_DISTANCE_METERS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Create representative-point and hospital snaps in deterministic ID order.

    Tract representative points use Shapely's representative_point method in
    EPSG:3310; this ensures the point lies within the polygon but does not claim
    that it represents residents or inhabited land.
    """
    if not math.isfinite(maximum_distance_meters) or maximum_distance_meters < 0:
        raise ValueError("maximum_distance_meters must be finite and nonnegative")
    tract_ordered = tracts.sort_values("GEOID", key=lambda col: col.astype(str))
    hospital_ordered = hospitals.sort_values("facility_id", key=lambda col: col.astype(str))
    tract_projector = Transformer.from_crs(tracts.crs, PROJECTED_CRS, always_xy=True)
    hospital_projector = Transformer.from_crs(hospitals.crs, PROJECTED_CRS, always_xy=True)
    origins: list[dict[str, Any]] = []
    for row in tract_ordered.itertuples():
        source_point = row.geometry.representative_point()
        valid_coordinates = _valid_source_coordinates(source_point, tracts.crs)
        point = Point(*tract_projector.transform(source_point.x, source_point.y)) if valid_coordinates else None
        snap = (
            _snap_point(point, node_frame, spatial_index, maximum_distance_meters)
            if point is not None and math.isfinite(point.x) and math.isfinite(point.y)
            else {"node_id": None, "snap_distance_m": None, "status": "invalid_coordinates"}
        )
        origins.append({
            "GEOID": str(row.GEOID),
            "population_estimate": float(row.population_estimate),
            "representative_point_method": "shapely_representative_point_in_epsg_3310",
            "representative_point_x_m": float(point.x) if point is not None and math.isfinite(point.x) else None,
            "representative_point_y_m": float(point.y) if point is not None and math.isfinite(point.y) else None,
            **snap,
        })
    destinations: list[dict[str, Any]] = []
    carried_fields = (
        "hospital_name", "city", "emergency_department_level_dec_31",
        "emergency_receiving_eligible", "emergency_receiving_classification",
        "trauma_center_designation", "emsa_trauma_designation_year_end",
        "general_acute_care_licensed_beds", "intensive_care_licensed_beds",
    )
    for row in hospital_ordered.itertuples():
        source_point = row.geometry
        valid_coordinates = _valid_source_coordinates(source_point, hospitals.crs)
        point = Point(*hospital_projector.transform(source_point.x, source_point.y)) if valid_coordinates else None
        snap = (
            _snap_point(point, node_frame, spatial_index, maximum_distance_meters)
            if point is not None and math.isfinite(point.x) and math.isfinite(point.y)
            else {"node_id": None, "snap_distance_m": None, "status": "invalid_coordinates"}
        )
        destination = {
            "facility_id": str(row.facility_id),
            "hospital_point_x_m": float(point.x) if point is not None and math.isfinite(point.x) else None,
            "hospital_point_y_m": float(point.y) if point is not None and math.isfinite(point.y) else None,
            **snap,
        }
        for name in carried_fields:
            value = getattr(row, name, None)
            if value is not None and not (isinstance(value, float) and math.isnan(value)):
                destination[name] = value.item() if hasattr(value, "item") else value
            else:
                destination[name] = None
        destinations.append(destination)
    return origins, destinations


def calculate_accessibility_matrix(
    graph: nx.MultiDiGraph,
    origins: list[dict[str, Any]],
    destinations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Run one Dijkstra search per hospital on the reversed directed graph.

    In a MultiDiGraph NetworkX's string-weight behavior uses the minimum weight
    among parallel edges, preserving the least-time edge between each node pair.
    Reversing the graph and searching from each hospital yields original
    origin-to-hospital directed travel times.
    """
    origin_ids = [str(row["GEOID"]) for row in origins]
    hospital_ids = [str(row["facility_id"]) for row in destinations]
    if len(set(origin_ids)) != len(origin_ids) or len(set(hospital_ids)) != len(hospital_ids):
        raise ValueError("Tract and hospital identifiers must each be unique")
    if origin_ids != sorted(origin_ids) or hospital_ids != sorted(hospital_ids):
        raise ValueError("Origin and hospital rows must be sorted by identifier")
    reversed_graph = graph.reverse(copy=False)
    hospital_distances: dict[str, dict[Any, float]] = {}
    for destination in destinations:
        node = destination.get("node_id")
        if destination.get("status") != "valid" or node not in graph:
            hospital_distances[destination["facility_id"]] = {}
            continue
        hospital_distances[destination["facility_id"]] = nx.single_source_dijkstra_path_length(
            reversed_graph,
            source=node,
            weight="travel_time",
        )

    travel_times: list[list[float | None]] = []
    route_status: list[list[str]] = []
    for origin in origins:
        times_for_origin: list[float | None] = []
        status_for_origin: list[str] = []
        for destination in destinations:
            if (
                origin.get("status") != "valid" or origin.get("node_id") not in graph
                or destination.get("status") != "valid" or destination.get("node_id") not in graph
            ):
                times_for_origin.append(None)
                status_for_origin.append("unknown")
                continue
            seconds = hospital_distances[destination["facility_id"]].get(origin["node_id"])
            if seconds is None:
                times_for_origin.append(None)
                status_for_origin.append("unreachable")
            else:
                value = float(seconds)
                if not math.isfinite(value) or value < 0:
                    raise ValueError("Route travel times must be finite and nonnegative")
                times_for_origin.append(value)
                status_for_origin.append("reachable")
        travel_times.append(times_for_origin)
        route_status.append(status_for_origin)
    return {
        "tract_geoids": origin_ids,
        "hospital_facility_ids": hospital_ids,
        "travel_time_seconds": travel_times,
        "route_status": route_status,
    }


def build_accessibility_artifact(
    graph: nx.MultiDiGraph,
    origins: list[dict[str, Any]],
    destinations: list[dict[str, Any]],
    *,
    graph_downloaded: bool,
    graph_path: Path = GRAPH_PATH,
    buffer_meters: float = COUNTY_BUFFER_METERS,
    maximum_snap_distance_meters: float = MAX_SNAP_DISTANCE_METERS,
    retrieval_date: str | None = None,
) -> dict[str, Any]:
    """Build versioned matrix artifact with separate valid/unreachable states."""
    matrix = calculate_accessibility_matrix(graph, origins, destinations)
    statuses = matrix["route_status"]
    status_counts = {name: sum(cell == name for row in statuses for cell in row) for name in ("reachable", "unreachable", "unknown")}
    total_population = sum(float(row["population_estimate"]) for row in origins)
    valid_population = sum(float(row["population_estimate"]) for row in origins if row["status"] == "valid")
    invalid_origin_population = total_population - valid_population
    valid_origin_count = sum(row["status"] == "valid" for row in origins)
    valid_destination_count = sum(row["status"] == "valid" for row in destinations)
    population_with_unknown_route = sum(
        float(origin["population_estimate"])
        for origin, route_row in zip(origins, matrix["route_status"], strict=True)
        if "unknown" in route_row
    )
    node_x = [float(data["x"]) for _, data in graph.nodes(data=True) if "x" in data]
    node_y = [float(data["y"]) for _, data in graph.nodes(data=True) if "y" in data]
    graph_extent = [min(node_x), min(node_y), max(node_x), max(node_y)] if node_x and node_y else None
    query_extent = graph.graph.get("query_extent_wgs84")
    if isinstance(query_extent, str):
        try:
            query_extent = json.loads(query_extent)
        except json.JSONDecodeError:
            query_extent = None
    osm_retrieval_date = retrieval_date or graph.graph.get("retrieval_date_utc")
    result = {
        "schema_version": "1.0",
        "dataset_id": "la_county_hospital_accessibility_v1",
        "generated_at_utc": retrieval_date or datetime.now(timezone.utc).isoformat(),
        "source": {
            "name": "OpenStreetMap",
            "attribution": OSM_ATTRIBUTION,
            "license": OSM_LICENSE,
            "retrieval_date_utc": osm_retrieval_date,
            "graph_artifact": str(graph_path.relative_to(ROOT)) if graph_path.is_relative_to(ROOT) else graph_path.name,
            "graph_downloaded_this_run": graph_downloaded,
            "graph_nodes": graph.number_of_nodes(),
            "graph_directed_edges": graph.number_of_edges(),
            "graph_crs": str(graph.graph.get("crs", "unknown")),
            "graph_node_extent_wgs84": graph_extent,
            "download_query_extent_wgs84": query_extent,
            "network_type": "drive",
            "oneway_preserved": True,
            "retain_all_components": True,
            "buffer_distance_meters": buffer_meters,
            "edge_speed_method": "OSMnx mean maxspeed by highway type; classes with no tagged speeds use the mean of classes with observed speeds",
            "edge_travel_time_method": "length_m / (speed_kph * 1000 / 3600)",
        },
        "method": {
            "origin_point": "Shapely representative_point on tract geometry projected to EPSG:3310",
            "destination_point": "HCAI hospital Point geometry",
            "snapping": "nearest projected graph node using Shapely STRtree; over-threshold locations are invalid/unknown",
            "maximum_snap_distance_meters": maximum_snap_distance_meters,
            "route_direction": "tract origin to hospital destination on directed drive graph",
            "shortest_path": "one single-source Dijkstra search per hospital on reversed directed graph; parallel edges use minimum travel_time",
            "travel_time_interpretation": "estimated free-flow driving time, not observed traffic, ambulance response time, or disaster-specific road conditions",
        },
        "coverage": {
            "tract_count": len(origins),
            "valid_origin_count": valid_origin_count,
            "invalid_origin_count": len(origins) - valid_origin_count,
            "population_total": total_population,
            "population_with_valid_origin_snap": valid_population,
            "population_with_invalid_origin_snap": invalid_origin_population,
            "population_with_incomplete_routing_coverage": population_with_unknown_route,
            "population_coverage_fraction": valid_population / total_population if total_population else None,
            "hospital_count": len(destinations),
            "valid_hospital_destination_count": valid_destination_count,
            "invalid_hospital_destination_count": len(destinations) - valid_destination_count,
            "origin_destination_pair_count": len(origins) * len(destinations),
            "reachable_pair_count": status_counts["reachable"],
            "unreachable_pair_count": status_counts["unreachable"],
            "unknown_pair_count": status_counts["unknown"],
        },
        "origins": origins,
        "destinations": destinations,
        **matrix,
    }
    validate_accessibility_artifact(result)
    return result


def validate_accessibility_artifact(artifact: dict[str, Any]) -> None:
    """Validate deterministic matrix shape, identifiers, statuses, and totals."""
    origins = artifact["origins"]
    destinations = artifact["destinations"]
    geoids = artifact["tract_geoids"]
    facility_ids = artifact["hospital_facility_ids"]
    times = artifact["travel_time_seconds"]
    statuses = artifact["route_status"]
    if len(set(geoids)) != len(geoids) or geoids != sorted(geoids):
        raise ValueError("tract_geoids must be unique and sorted")
    if len(set(facility_ids)) != len(facility_ids) or facility_ids != sorted(facility_ids):
        raise ValueError("hospital_facility_ids must be unique and sorted")
    if [row["GEOID"] for row in origins] != geoids or [row["facility_id"] for row in destinations] != facility_ids:
        raise ValueError("Matrix identifiers must match metadata order")
    if len(times) != len(geoids) or len(statuses) != len(geoids):
        raise ValueError("Matrix row count does not match tract count")
    for time_row, status_row in zip(times, statuses, strict=True):
        if len(time_row) != len(facility_ids) or len(status_row) != len(facility_ids):
            raise ValueError("Matrix column count does not match hospital count")
        for seconds, status in zip(time_row, status_row, strict=True):
            if status not in {"reachable", "unreachable", "unknown"}:
                raise ValueError(f"Invalid routing status: {status}")
            if status == "reachable":
                if seconds is None or not math.isfinite(float(seconds)) or float(seconds) < 0:
                    raise ValueError("Reachable routes require finite nonnegative travel times")
            elif seconds is not None:
                raise ValueError("Unreachable and unknown routes must not have travel times")
    coverage = artifact["coverage"]
    if coverage["origin_destination_pair_count"] != len(geoids) * len(facility_ids):
        raise ValueError("Coverage pair count does not match matrix dimensions")
    flattened_statuses = [status for row in statuses for status in row]
    for name in ("reachable", "unreachable", "unknown"):
        if coverage[f"{name}_pair_count"] != flattened_statuses.count(name):
            raise ValueError(f"Coverage {name} count does not match route-status matrix")
    input_population = sum(float(row["population_estimate"]) for row in origins)
    valid_population = sum(float(row["population_estimate"]) for row in origins if row["status"] == "valid")
    if not math.isclose(coverage["population_total"], input_population, rel_tol=1e-12, abs_tol=1e-9):
        raise ValueError("Population coverage total does not match origin metadata")
    if not math.isclose(coverage["population_with_valid_origin_snap"], valid_population, rel_tol=1e-12, abs_tol=1e-9):
        raise ValueError("Population with valid origin snaps does not match origin metadata")


def write_artifact(artifact: dict[str, Any], output_path: Path = OUTPUT_PATH) -> int:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(artifact, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return output_path.stat().st_size


def run_pipeline(
    *,
    download: bool = False,
    graph_path: Path = GRAPH_PATH,
    output_path: Path = OUTPUT_PATH,
    buffer_meters: float = COUNTY_BUFFER_METERS,
    maximum_snap_distance_meters: float = MAX_SNAP_DISTANCE_METERS,
) -> dict[str, Any]:
    """Generate the artifact from local inputs and a cached/downloaded OSM graph."""
    started = time.perf_counter()
    memory_before, _ = _process_memory_bytes()
    tracts, hospitals = load_processed_inputs()
    boundary = county_download_geometry(tracts, buffer_meters)
    graph_started = time.perf_counter()
    graph, graph_downloaded = load_or_download_graph(graph_path, CACHE_DIR, download, boundary)
    graph_seconds = time.perf_counter() - graph_started
    routing_started = time.perf_counter()
    graph = prepare_routing_graph(graph)
    nodes, spatial_index = graph_node_index(graph)
    origins, destinations = snap_origins_and_hospitals(
        tracts, hospitals, nodes, spatial_index, maximum_snap_distance_meters
    )
    artifact = build_accessibility_artifact(
        graph,
        origins,
        destinations,
        graph_downloaded=graph_downloaded,
        graph_path=graph_path,
        buffer_meters=buffer_meters,
        maximum_snap_distance_meters=maximum_snap_distance_meters,
    )
    memory_after, peak_memory = _process_memory_bytes()
    artifact["performance"] = {
        "graph_load_or_download_seconds": round(graph_seconds, 3),
        "routing_and_matrix_seconds": round(time.perf_counter() - routing_started, 3),
        "total_preprocessing_seconds": round(time.perf_counter() - started, 3),
        "process_working_set_before_bytes": memory_before,
        "process_working_set_after_bytes": memory_after,
        "process_peak_working_set_bytes": peak_memory,
    }
    artifact_bytes = write_artifact(artifact, output_path)
    return {"artifact": artifact, "artifact_bytes": artifact_bytes, "output_path": output_path}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="download/refresh the buffered OSM graph through the OSMnx cache")
    parser.add_argument("--graph", type=Path, default=GRAPH_PATH, help="local OSMnx GraphML path (ignored data/raw by default)")
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH, help="processed matrix JSON path")
    parser.add_argument("--buffer-meters", type=float, default=COUNTY_BUFFER_METERS)
    parser.add_argument("--max-snap-distance-meters", type=float, default=MAX_SNAP_DISTANCE_METERS)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run_pipeline(
        download=args.download,
        graph_path=args.graph,
        output_path=args.output,
        buffer_meters=args.buffer_meters,
        maximum_snap_distance_meters=args.max_snap_distance_meters,
    )
    print(json.dumps({"output_path": str(result["output_path"]), "artifact_bytes": result["artifact_bytes"], "coverage": result["artifact"]["coverage"], "performance": result["artifact"]["performance"]}, indent=2))


if __name__ == "__main__":
    main()
