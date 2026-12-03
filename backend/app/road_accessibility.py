"""Directed public-road travel times; no measured traffic or patient-flow model."""

from collections import defaultdict
from dataclasses import dataclass
import heapq
import math
import re

from pyproj import Transformer
from shapely.geometry import LineString, Point


# Assumed mph only where OSM has no usable posted speed; not disaster traffic.
DEFAULT_SPEED_MPH = {
    "motorway": 65, "motorway_link": 30, "trunk": 55, "trunk_link": 30,
    "primary": 35, "primary_link": 25, "secondary": 30, "secondary_link": 25,
    "tertiary": 25, "tertiary_link": 20, "residential": 25,
    "unclassified": 25, "living_street": 10, "service": 10, "road": 20,
}


@dataclass(frozen=True, slots=True)
class RoadEdge:
    u: int
    v: int
    way_id: int
    name: str
    highway: str
    length_m: float
    seconds: float
    speed_source: str = "class_default"


@dataclass
class RoadGraph:
    nodes: dict[int, tuple[float, float]]
    edges: dict[str, RoadEdge]


@dataclass(frozen=True, slots=True)
class HospitalPath:
    seconds: float
    facility_id: str
    next_edge_id: str | None


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance for WGS84 (longitude, latitude) coordinates."""
    lon1, lat1, lon2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12_742_008.8 * math.asin(math.sqrt(min(1, h)))


def _speed_mps(tags: dict[str, str]) -> tuple[float, str]:
    text = str(tags.get("maxspeed", "")).strip().lower()
    match = re.fullmatch(r"([+-]?[\d.]+)\s*(mph|km/h|kph)?", text)
    if match:
        value = float(match[1])
        if not math.isfinite(value) or value <= 0:
            raise ValueError("A road speed must be finite and positive.")
        return value * (0.44704 if match[2] == "mph" else 1 / 3.6), "osm_maxspeed"
    return DEFAULT_SPEED_MPH[tags["highway"]] * 0.44704, "class_default"


def build_road_graph(osm: dict) -> RoadGraph:
    """Keep public driving ways, individual OSM segments and their directions."""
    elements = osm.get("elements")
    if not isinstance(elements, list) or osm.get("remark"):
        raise ValueError("OSM input must be a complete Overpass elements response.")
    nodes = {}
    for item in elements:
        if item.get("type") == "node":
            lon, lat = float(item["lon"]), float(item["lat"])
            if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError("Invalid OSM coordinates.")
            nodes[int(item["id"])] = (lon, lat)
    edges = {}
    for way in elements:
        tags = way.get("tags", {})
        if way.get("type") != "way" or tags.get("highway") not in DEFAULT_SPEED_MPH:
            continue
        if tags.get("area") == "yes" or any(tags.get(key) in {"no", "private"} for key in ("access", "vehicle", "motor_vehicle", "motorcar")):
            continue
        way_nodes = way.get("nodes", [])
        if len(way_nodes) < 2 or any(node not in nodes for node in way_nodes):
            raise ValueError(f"Way {way.get('id')} has missing road nodes.")
        speed, speed_source = _speed_mps(tags)
        oneway = str(tags.get("oneway", "")).lower()
        reverse_only = oneway == "-1"
        forward_only = oneway in {"yes", "true", "1"} or (
            oneway not in {"no", "false", "0"} and (tags.get("junction") == "roundabout" or tags["highway"] == "motorway")
        )
        for index, (u, v) in enumerate(zip(way_nodes, way_nodes[1:])):
            length = distance_m(nodes[u], nodes[v])
            if length == 0:
                continue
            directions = [(v, u)] if reverse_only else [(u, v)] if forward_only else [(u, v), (v, u)]
            for start, end in directions:
                key = f"{way['id']}:{index}:{start}>{end}"
                edges[key] = RoadEdge(start, end, int(way["id"]), tags.get("name", tags.get("ref", "Unnamed road")), tags["highway"], length, length / speed, speed_source)
    used_nodes = {node for edge in edges.values() for node in (edge.u, edge.v)}
    if not edges:
        raise ValueError("The OSM response contains no supported public driving edges.")
    return RoadGraph({node: nodes[node] for node in used_nodes}, edges)


def nearest_hospital_paths(
    graph: RoadGraph,
    hospital_nodes: dict[int, str],
    blocked_edges: set[str] | frozenset[str] = frozenset(),
) -> dict[int, HospitalPath]:
    """Reverse multi-source Dijkstra gives origin-to-hospital travel times."""
    if not hospital_nodes or any(node not in graph.nodes for node in hospital_nodes):
        raise ValueError("At least one destination must be on the road graph.")
    if set(blocked_edges) - graph.edges.keys():
        raise ValueError("Closure includes unknown directed road segments.")
    incoming = defaultdict(list)
    for key, edge in graph.edges.items():
        if not math.isfinite(edge.seconds) or edge.seconds <= 0:
            raise ValueError("Road travel times must be finite and positive.")
        if key not in blocked_edges:
            incoming[edge.v].append((key, edge))
    paths = {node: HospitalPath(0, facility, None) for node, facility in hospital_nodes.items()}
    queue = [(0, facility, node) for node, facility in hospital_nodes.items()]
    heapq.heapify(queue)
    while queue:
        seconds, facility, node = heapq.heappop(queue)
        current = paths[node]
        if (seconds, facility) != (current.seconds, current.facility_id):
            continue
        for key, edge in incoming[node]:
            candidate = (seconds + edge.seconds, facility)
            previous = paths.get(edge.u)
            if previous is None or candidate < (previous.seconds, previous.facility_id):
                paths[edge.u] = HospitalPath(candidate[0], facility, key)
                heapq.heappush(queue, (*candidate, edge.u))
    return paths


def route_edge_ids(graph: RoadGraph, origin: int, paths: dict[int, HospitalPath]) -> list[str]:
    if origin not in paths:
        return []
    route = []
    node = origin
    while paths[node].next_edge_id is not None:
        key = paths[node].next_edge_id
        route.append(key)
        node = graph.edges[key].v
        if len(route) > len(graph.nodes):
            raise ValueError("A route unexpectedly contains a cycle.")
    return route


def _named_edges(graph: RoadGraph, names: set[str]) -> dict[str, RoadEdge]:
    normalized = {name.casefold().strip() for name in names}
    return {key: edge for key, edge in graph.edges.items() if edge.name.casefold().strip() in normalized}


def _intersection_nodes(roads: dict[str, RoadEdge], cross_roads: dict[str, RoadEdge]) -> set[int]:
    road_nodes = {node for edge in roads.values() for node in (edge.u, edge.v)}
    return road_nodes & {node for edge in cross_roads.values() for node in (edge.u, edge.v)}


def match_corridor(graph: RoadGraph, names: set[str], start_names: set[str], end_names: set[str]) -> set[str]:
    """Trace the named corridor between actual shared OSM intersection nodes."""
    roads = _named_edges(graph, names)
    starts = _intersection_nodes(roads, _named_edges(graph, start_names))
    ends = _intersection_nodes(roads, _named_edges(graph, end_names))
    if not starts or not ends or starts & ends:
        raise ValueError("Corridor endpoints must be distinct named road intersections.")
    adjacency = defaultdict(list)
    for edge in roads.values():
        adjacency[edge.u].append((edge.v, edge.length_m))
        adjacency[edge.v].append((edge.u, edge.length_m))
    matched_pairs = set()
    corridor_lines = []
    projection = Transformer.from_crs("EPSG:4326", "EPSG:3310", always_xy=True)
    for start in sorted(starts):
        queue = [(0, start)]
        distances = {start: 0}
        previous = {}
        while queue:
            length, node = heapq.heappop(queue)
            if length != distances[node]:
                continue
            if node in ends:
                trace = [node]
                while node != start:
                    parent = previous[node]
                    matched_pairs.add(tuple(sorted((parent, node))))
                    node = parent
                    trace.append(node)
                corridor_lines.append(LineString([projection.transform(*graph.nodes[item]) for item in trace]))
                break
            for neighbor, edge_length in adjacency[node]:
                candidate = length + edge_length
                if candidate < distances.get(neighbor, math.inf):
                    distances[neighbor] = candidate
                    previous[neighbor] = node
                    heapq.heappush(queue, (candidate, neighbor))
    result = {key for key, edge in roads.items() if tuple(sorted((edge.u, edge.v))) in matched_pairs}
    if not result:
        raise ValueError("No continuous named corridor connects the reported endpoints.")
    # shortcut: named parallel carriageways within 75 m; audit complex junctions before expanding beyond this prototype.
    for key, edge in roads.items():
        if key in result:
            continue
        a = Point(projection.transform(*graph.nodes[edge.u]))
        b = Point(projection.transform(*graph.nodes[edge.v]))
        midpoint = Point((a.x + b.x) / 2, (a.y + b.y) / 2)
        if any(line.distance(a) <= 75 and line.distance(b) <= 75 and 0.1 < line.project(midpoint) < line.length - 0.1 for line in corridor_lines):
            result.add(key)
    return result


def match_southbound_gate(graph: RoadGraph, names: set[str], cross_names: set[str]) -> set[str]:
    """Close only southbound departure edges at a verified named intersection."""
    roads = _named_edges(graph, names)
    intersections = _intersection_nodes(roads, _named_edges(graph, cross_names))
    if not intersections:
        raise ValueError("The reported roads have no shared driving intersection.")
    if any(distance_m(graph.nodes[a], graph.nodes[b]) > 250 for a in intersections for b in intersections):
        raise ValueError("Multiple distant intersections make this closure ambiguous.")
    result = {key for key, edge in roads.items() if edge.u in intersections and graph.nodes[edge.v][1] < graph.nodes[edge.u][1] - 1e-7}
    if not result:
        raise ValueError("No unambiguous southbound road departure was found.")
    return result


def compare_origins(origins: list[dict], baseline: dict[int, HospitalPath], scenario: dict[int, HospitalPath]) -> list[dict]:
    """Preserve missing coverage, disconnected origins and fractional estimates."""
    rows = []
    for origin in origins:
        population, adults = origin["population"], origin["adult_population"]
        if not (math.isfinite(population) and math.isfinite(adults) and 0 <= adults <= population):
            raise ValueError("Adult population must lie between zero and total population.")
        prevalence = origin.get("asthma_prevalence")
        if prevalence is not None and not (math.isfinite(prevalence) and 0 <= prevalence <= 100):
            raise ValueError("Asthma prevalence must be a percentage or null.")
        before, after = baseline.get(origin["node_id"]), scenario.get(origin["node_id"])
        if after and (before is None or after.seconds < before.seconds - 1e-7):
            raise ValueError("Removing road edges cannot improve travel time or create a route.")
        status = "baseline_unreachable" if before is None else "newly_unreachable" if after is None else "reachable"
        delay = max(0, (after.seconds - before.seconds) / 60) if before and after else None
        rows.append({
            **origin,
            "status": status,
            "baseline_minutes": before.seconds / 60 if before else None,
            "closure_minutes": after.seconds / 60 if after else None,
            "delay_minutes": delay,
            "baseline_hospital_id": before.facility_id if before else None,
            "closure_hospital_id": after.facility_id if after else None,
            "hospital_changed": bool(before and after and before.facility_id != after.facility_id),
            "estimated_adults_with_asthma": adults * prevalence / 100 if prevalence is not None else None,
        })
    return rows
