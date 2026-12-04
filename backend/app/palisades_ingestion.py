"""Build one auditable, offline Palisades reported-closure routing prototype."""

import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import zipfile

import numpy as np
from pyproj import Transformer
from shapely import points
from shapely.strtree import STRtree

from app.road_accessibility import (
    DEFAULT_SPEED_MPH, build_road_graph, compare_origins, distance_m,
    match_corridor, match_southbound_gate, nearest_hospital_paths, route_edge_ids,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT_DIR / "data" / "raw" / "palisades"
RESULT_PATH = ROOT_DIR / "data" / "processed" / "palisades_accessibility.json"
SCENARIO_PATH = ROOT_DIR / "data" / "scenarios" / "palisades_20250108.json"
STUDY_BOUNDS = (-118.69, 34.00, -118.48, 34.18)
MAX_SNAP_METERS = 500


def read_census_blocks(path: Path, bounds: tuple[float, float, float, float]) -> list[dict]:
    """Read official PL94-171 geographic fields and P3 total adults (18+)."""
    west, south, east, north = bounds
    blocks = {}
    with zipfile.ZipFile(path) as archive:
        with archive.open("cageo2020.pl") as stream:
            for line in stream:
                # Only selected numeric/code fields are ASCII; place names can use legacy encoding.
                row = line.rstrip(b"\r\n").split(b"|")
                if len(row) != 97:
                    raise ValueError("Unexpected Census 2020 geographic record layout.")
                if row[2] != b"750" or row[12] != b"06" or row[14] != b"037":
                    continue
                lon, lat, population = float(row[93]), float(row[92]), int(row[90])
                if not (west <= lon <= east and south <= lat <= north) or population <= 0:
                    continue
                logrecno, geoid = row[7].decode("ascii"), row[9].decode("ascii")
                if logrecno in blocks or len(geoid) != 15 or not geoid.isdigit():
                    raise ValueError("Duplicate or invalid Census block identifier.")
                blocks[logrecno] = {"geoid": geoid, "tract_geoid": geoid[:11], "population": population, "longitude": lon, "latitude": lat}
        with archive.open("ca000022020.pl") as stream:
            for line in stream:
                row = line.rstrip(b"\r\n").split(b"|")
                logrecno = row[4].decode("ascii")
                if logrecno in blocks:
                    if "adult_population" in blocks[logrecno]:
                        raise ValueError("Duplicate Census adult-population record.")
                    adults = int(row[5])
                    if not 0 <= adults <= blocks[logrecno]["population"]:
                        raise ValueError("Census adult count exceeds total population.")
                    blocks[logrecno]["adult_population"] = adults
    if not blocks or any("adult_population" not in block for block in blocks.values()):
        raise ValueError("Populated study blocks or their adult counts are missing.")
    return sorted(blocks.values(), key=lambda block: block["geoid"])


def read_places(path: Path) -> dict[str, float | None]:
    rates = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"tractfips", "casthma_crudeprev"} <= set(reader.fieldnames or []):
            raise ValueError("PLACES input lacks tract IDs or current-asthma prevalence.")
        for row in reader:
            geoid = row["tractfips"]
            value = row["casthma_crudeprev"].strip()
            rate = float(value) if value else None
            if len(geoid) != 11 or not geoid.isdigit() or geoid in rates:
                raise ValueError("Invalid or duplicate PLACES tract identifier.")
            if rate is not None and not (math.isfinite(rate) and 0 <= rate <= 100):
                raise ValueError("Invalid PLACES prevalence percentage.")
            rates[geoid] = rate
    return rates


def summarize(rows: list[dict], threshold: float = 15) -> dict:
    if not math.isfinite(threshold) or threshold <= 0:
        raise ValueError("Additional-delay threshold must be finite and positive.")
    delayed = [row for row in rows if row["delay_minutes"] is not None and row["delay_minutes"] >= threshold]
    disconnected = [row for row in rows if row["status"] == "newly_unreachable"]
    def asthma_total(group):
        return sum(row["estimated_adults_with_asthma"] for row in group) if all(row["estimated_adults_with_asthma"] is not None for row in group) else None
    return {
        "threshold_minutes": threshold,
        "delayed_population": sum(row["population"] for row in delayed),
        "delayed_block_count": len(delayed),
        "delayed_estimated_adults_with_asthma": asthma_total(delayed),
        "delayed_asthma_missing_population": sum(row["population"] for row in delayed if row["estimated_adults_with_asthma"] is None),
        "newly_unreachable_population": sum(row["population"] for row in rows if row["status"] == "newly_unreachable"),
        "newly_unreachable_estimated_adults_with_asthma": asthma_total(disconnected),
        "baseline_unreachable_population": sum(row["population"] for row in rows if row["status"] == "baseline_unreachable"),
        "changed_hospital_population": sum(row["population"] for row in rows if row["hospital_changed"]),
        "asthma_missing_population": sum(row["population"] for row in rows if row["estimated_adults_with_asthma"] is None),
        "max_finite_delay_minutes": max((row["delay_minutes"] for row in rows if row["delay_minutes"] is not None), default=None),
    }


def _feature(geometry: dict, properties: dict) -> dict:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def _collection(features: list[dict]) -> dict:
    return {"type": "FeatureCollection", "features": features}


def build_palisades_dataset() -> dict:
    scenario = json.loads(SCENARIO_PATH.read_text())
    road_path = RAW_DIR / "roads.json"
    osm = json.loads(road_path.read_text())
    graph = build_road_graph(osm)
    print(f"Road graph: {len(graph.nodes):,} nodes, {len(graph.edges):,} directed segments", flush=True)
    blocked = set()
    closure_features = []
    for closure in scenario["closures"]:
        names = set(closure["road_names"])
        if closure["kind"] == "corridor":
            matches = match_corridor(graph, names, set(closure["start_cross_names"]), set(closure["end_cross_names"]))
        elif closure["kind"] == "southbound_gate":
            matches = match_southbound_gate(graph, names, set(closure["cross_names"]))
        else:
            raise ValueError("Unsupported curated road restriction.")
        blocked.update(matches)
        segments = {tuple(sorted((graph.edges[key].u, graph.edges[key].v))) for key in matches}
        coords = [[graph.nodes[u], graph.nodes[v]] for u, v in sorted(segments)]
        properties = {**closure, "classification": "reported_restriction_with_modeled_mapping", "directed_segment_count": len(matches), "length_m": sum(distance_m(graph.nodes[u], graph.nodes[v]) for u, v in segments), "osm_way_ids": sorted({graph.edges[key].way_id for key in matches}), "directed_edge_ids": sorted(matches)}
        closure_features.append(_feature({"type": "MultiLineString", "coordinates": coords}, properties))
        print(f"Closure {closure['id']}: {len(matches)} directed segments, {properties['length_m']:.0f} m", flush=True)

    local_nodes = {node for edge in graph.edges.values() if edge.highway not in {"motorway", "motorway_link", "trunk", "trunk_link"} for node in (edge.u, edge.v)}
    node_ids = np.asarray(sorted(local_nodes), dtype=np.int64)
    coordinates = np.asarray([graph.nodes[int(node)] for node in node_ids])
    projection = Transformer.from_crs("EPSG:4326", "EPSG:3310", always_xy=True)
    xs, ys = projection.transform(coordinates[:, 0], coordinates[:, 1])
    tree = STRtree(points(xs, ys))

    def snap(lon: float, lat: float) -> tuple[int, float]:
        x, y = projection.transform(lon, lat)
        index = int(tree.nearest(points(x, y)))
        return int(node_ids[index]), math.hypot(x - xs[index], y - ys[index])

    hospital_data = json.loads((ROOT_DIR / "data/processed/la_county_hospitals_2025.geojson").read_text())
    road_bounds = scenario["road_query_bounds"]
    hospital_nodes = {}
    hospital_features = []
    hospital_exclusions = []
    for feature in hospital_data["features"]:
        p = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"]
        if not (road_bounds[0] <= lon <= road_bounds[2] and road_bounds[1] <= lat <= road_bounds[3]):
            continue
        if p["emergency_department_level_jan_1"] not in {"Basic", "Comprehensive", "Standby"}:
            hospital_exclusions.append({"facility_id": p["facility_id"], "reason": "January 1 ED level not reported"})
            continue
        node, offset = snap(lon, lat)
        if offset > MAX_SNAP_METERS:
            hospital_exclusions.append({"facility_id": p["facility_id"], "reason": "public-road snap exceeds 500 m", "snap_distance_m": offset})
            continue
        hospital_nodes[node] = min(hospital_nodes.get(node, p["facility_id"]), p["facility_id"])
        hospital_features.append(_feature(feature["geometry"], {"facility_id": p["facility_id"], "hospital_name": p["hospital_name"], "ed_level_jan_1": p["emergency_department_level_jan_1"], "node_id": node, "snap_distance_m": offset}))
    baseline = nearest_hospital_paths(graph, hospital_nodes)
    changed = nearest_hospital_paths(graph, hospital_nodes, blocked)
    print(f"Paired routing complete; {len(hospital_features)} modeled hospital destinations", flush=True)

    blocks = read_census_blocks(RAW_DIR / "ca2020.pl.zip", STUDY_BOUNDS)
    places_metadata = json.loads((RAW_DIR / "places_metadata.json").read_text())
    if "2025" not in places_metadata.get("name", ""):
        raise ValueError("This scenario expects the documented PLACES 2025 release.")
    rates = read_places(RAW_DIR / "places_la.csv")
    origins, excluded = [], []
    for block in blocks:
        node, offset = snap(block["longitude"], block["latitude"])
        if offset > MAX_SNAP_METERS:
            excluded.append({**block, "reason": "public-road snap exceeds 500 m", "snap_distance_m": offset})
        else:
            origins.append({**block, "node_id": node, "snap_distance_m": offset, "asthma_prevalence": rates.get(block["tract_geoid"])})
    rows = compare_origins(origins, baseline, changed)
    origin_features = [_feature({"type": "Point", "coordinates": [row["longitude"], row["latitude"]]}, row) for row in rows]
    disconnected = sorted((row for row in rows if row["status"] == "newly_unreachable"), key=lambda row: -row["population"])
    reachable = sorted((row for row in rows if row["delay_minutes"] is not None), key=lambda row: (-(row["delay_minutes"] or 0), -row["population"]))
    ranked = disconnected[:6] + reachable[:6]
    examples = []
    for row in ranked[:12]:
        routes = {}
        for name, paths in [("baseline", baseline), ("closure", changed)]:
            keys = route_edge_ids(graph, row["node_id"], paths)
            if name == "closure" and blocked.intersection(keys):
                raise ValueError("A closure-case example traverses a closed segment.")
            coords = [graph.nodes[graph.edges[keys[0]].u]] + [graph.nodes[graph.edges[key].v] for key in keys] if keys else []
            routes[name] = {"type": "LineString", "coordinates": coords} if len(coords) >= 2 else None
        examples.append({"geoid": row["geoid"], **routes})

    input_population = sum(block["population"] for block in blocks)
    analyzed_population = sum(row["population"] for row in rows)
    excluded_population = sum(block["population"] for block in excluded)
    if input_population != analyzed_population + excluded_population:
        raise ValueError("Study population is not conserved.")
    provenance = []
    for filename in ["roads.json", "ca2020.pl.zip", "places_la.csv", "places_metadata.json", "calfire_20250108.html"]:
        path = RAW_DIR / filename
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        provenance.append({"file": filename, "sha256": digest, "bytes": path.stat().st_size})
    result = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scenario": {key: value for key, value in scenario.items() if key != "closures"},
        "study_bounds": STUDY_BOUNDS,
        "network": {"snapshot_at_utc": osm["osm3s"]["timestamp_osm_base"], "node_count": len(graph.nodes), "directed_segment_count": len(graph.edges), "closed_directed_segment_count": len(blocked), "posted_speed_segment_count": sum(edge.speed_source == "osm_maxspeed" for edge in graph.edges.values()), "default_speed_mph": DEFAULT_SPEED_MPH, "max_snap_meters": MAX_SNAP_METERS, "license": "OpenStreetMap contributors, ODbL 1.0"},
        "coverage": {"input_block_count": len(blocks), "analyzed_block_count": len(rows), "excluded_block_count": len(excluded), "input_population": input_population, "analyzed_population": analyzed_population, "excluded_population": excluded_population, "modeled_hospital_count": len(hospital_features), "distinct_hospital_nodes": len(hospital_nodes), "hospital_exclusions": hospital_exclusions, "excluded_blocks": excluded},
        "sources": scenario["sources"],
        "assumptions": scenario["assumptions"],
        "closures": _collection(closure_features),
        "origins": _collection(origin_features),
        "hospitals": _collection(hospital_features),
        "route_examples": examples,
        "summary": summarize(rows),
        "quality": {"population_conserved": True, "closure_routes_avoid_blocked_edges": True, "travel_time_monotonicity_checked": True},
        "raw_files": provenance,
    }
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = RESULT_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(RESULT_PATH)
    return result


def main() -> int:
    try:
        result = build_palisades_dataset()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(f"Palisades ingestion failed: {exc}")
        return 1
    print(json.dumps({"coverage": {key: value for key, value in result["coverage"].items() if key not in {"excluded_blocks", "hospital_exclusions"}}, "summary": result["summary"], "result": str(RESULT_PATH)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
