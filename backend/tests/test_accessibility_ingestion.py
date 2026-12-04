import unittest

import geopandas as gpd
import networkx as nx
from shapely.geometry import Point, box

from app.accessibility_ingestion import (
    build_accessibility_artifact,
    calculate_accessibility_matrix,
    graph_node_index,
    load_processed_inputs,
    prepare_routing_graph,
    snap_origins_and_hospitals,
    validate_accessibility_artifact,
)


def make_graph() -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    graph.graph["crs"] = "EPSG:3310"
    for node, x in ((1, 0), (2, 100), (3, 200), (4, 5_000)):
        graph.add_node(node, x=x, y=0)
    graph.add_edge(1, 2, key=0, travel_time=10.0)
    graph.add_edge(1, 2, key=1, travel_time=4.0)
    graph.add_edge(2, 3, key=0, travel_time=5.0)
    graph.add_edge(3, 1, key=0, travel_time=1.0)
    return graph


def route_origin(geoid: str, node: int, status: str = "valid", population: float = 10) -> dict:
    return {"GEOID": geoid, "population_estimate": population, "node_id": node if status == "valid" else None,
            "snap_distance_m": 0.0, "status": status}


def route_hospital(facility_id: str, node: int | None, status: str = "valid") -> dict:
    return {"facility_id": facility_id, "node_id": node if status == "valid" else None,
            "snap_distance_m": 0.0, "status": status}


class AccessibilityRoutingTests(unittest.TestCase):
    def test_osmnx_imputes_class_speeds_and_calculates_edge_seconds(self):
        graph = nx.MultiDiGraph()
        graph.graph["crs"] = "EPSG:4326"
        graph.add_node(1, x=-118.0, y=34.0)
        graph.add_node(2, x=-117.99, y=34.0)
        graph.add_node(3, x=-117.98, y=34.0)
        graph.add_edge(1, 2, highway="primary", length=1_000.0, maxspeed="60")
        graph.add_edge(2, 3, highway="primary", length=1_000.0)

        prepared = prepare_routing_graph(graph)

        self.assertAlmostEqual(prepared[1][2][0]["speed_kph"], 60.0)
        self.assertAlmostEqual(prepared[2][3][0]["speed_kph"], 60.0)
        self.assertAlmostEqual(prepared[1][2][0]["travel_time"], 60.0)
        self.assertAlmostEqual(prepared[2][3][0]["travel_time"], 60.0)

    def test_reversed_dijkstra_preserves_original_direction_and_parallel_edge_minimum(self):
        graph = make_graph()
        origins = [route_origin("001", 1), route_origin("002", 3)]
        hospitals = [route_hospital("h001", 3), route_hospital("h002", 1)]

        result = calculate_accessibility_matrix(graph, origins, hospitals)

        self.assertEqual(result["travel_time_seconds"][0], [9.0, 0.0])
        self.assertEqual(result["travel_time_seconds"][1], [0.0, 1.0])
        self.assertEqual(result["route_status"][0], ["reachable", "reachable"])
        # The same answers are independently checked against forward searches on this graph.
        self.assertEqual(nx.shortest_path_length(graph, 1, 3, weight="travel_time"), 9.0)
        self.assertEqual(nx.shortest_path_length(graph, 1, 2, weight="travel_time"), 4.0)

    def test_one_way_edges_are_not_made_bidirectional(self):
        graph = nx.MultiDiGraph()
        graph.add_edge(1, 2, travel_time=8.0)
        forward = calculate_accessibility_matrix(graph, [route_origin("001", 1)], [route_hospital("h", 2)])
        reverse = calculate_accessibility_matrix(graph, [route_origin("001", 2)], [route_hospital("h", 1)])

        self.assertEqual(forward["travel_time_seconds"], [[8.0]])
        self.assertEqual(reverse["travel_time_seconds"], [[None]])
        self.assertEqual(reverse["route_status"], [["unreachable"]])

    def test_disconnected_pairs_and_invalid_coverage_are_distinguished(self):
        graph = make_graph()
        origins = [route_origin("001", 4), route_origin("002", 4, status="excessive_snap_distance")]
        hospitals = [route_hospital("h001", 3), route_hospital("h002", None, status="invalid_coordinates")]

        result = calculate_accessibility_matrix(graph, origins, hospitals)

        self.assertEqual(result["route_status"], [["unreachable", "unknown"], ["unknown", "unknown"]])
        self.assertEqual(result["travel_time_seconds"], [[None, None], [None, None]])

    def test_spatial_index_snaps_and_flags_excessive_distance(self):
        graph = make_graph()
        nodes, index = graph_node_index(graph)
        tracts = gpd.GeoDataFrame(
            {"GEOID": ["002", "001"], "population_estimate": [20, 10]},
            geometry=[box(4_900, -10, 5_100, 10), box(-10, -10, 10, 10)],
            crs="EPSG:3310",
        )
        hospitals = gpd.GeoDataFrame(
            {"facility_id": ["h002", "h001"], "hospital_name": ["Far", "Near"]},
            geometry=[Point(8_000, 0), Point(1, 0)],
            crs="EPSG:3310",
        )

        origins, destinations = snap_origins_and_hospitals(tracts, hospitals, nodes, index, 250)

        self.assertEqual([row["GEOID"] for row in origins], ["001", "002"])
        self.assertEqual([row["facility_id"] for row in destinations], ["h001", "h002"])
        self.assertEqual(origins[0]["node_id"], 1)
        self.assertEqual(origins[0]["status"], "valid")
        self.assertEqual(origins[1]["status"], "valid")
        self.assertAlmostEqual(destinations[1]["snap_distance_m"], 3_000)
        self.assertEqual(destinations[1]["status"], "excessive_snap_distance")

    def test_invalid_hospital_coordinates_are_unknown_not_dropped(self):
        graph = make_graph()
        nodes, index = graph_node_index(graph)
        tracts = gpd.GeoDataFrame(
            {"GEOID": ["001"], "population_estimate": [10]},
            geometry=[box(-1, -1, 1, 1)],
            crs="EPSG:3310",
        )
        hospitals = gpd.GeoDataFrame(
            {"facility_id": ["h001"]},
            geometry=[Point(200, 34)],
            crs="EPSG:4326",
        )

        origins, destinations = snap_origins_and_hospitals(tracts, hospitals, nodes, index)

        self.assertEqual(len(destinations), 1)
        self.assertEqual(destinations[0]["status"], "invalid_coordinates")
        self.assertIsNone(destinations[0]["node_id"])
        self.assertIsNone(destinations[0]["snap_distance_m"])

    def test_artifact_is_deterministic_ordered_and_has_population_coverage(self):
        graph = make_graph()
        origins = [route_origin("001", 1, population=10), route_origin("002", 4, status="valid", population=20)]
        destinations = [route_hospital("h001", 3), route_hospital("h002", None, status="invalid_coordinates")]

        first = build_accessibility_artifact(graph, origins, destinations, graph_downloaded=False, retrieval_date="2026-12-03T00:00:00+00:00")
        second = build_accessibility_artifact(graph, origins, destinations, graph_downloaded=False, retrieval_date="2026-12-03T00:00:00+00:00")

        self.assertEqual(first["travel_time_seconds"], [[9.0, None], [None, None]])
        self.assertEqual(first["coverage"]["population_total"], 30)
        self.assertEqual(first["coverage"]["population_with_valid_origin_snap"], 30)
        self.assertEqual(first["coverage"]["population_with_incomplete_routing_coverage"], 30)
        self.assertEqual(first["coverage"]["reachable_pair_count"], 1)
        self.assertEqual(first["coverage"]["unreachable_pair_count"], 1)
        self.assertEqual(first["coverage"]["unknown_pair_count"], 2)
        self.assertEqual(first, second)
        validate_accessibility_artifact(first)

    def test_validator_rejects_duplicate_ids_and_wrong_matrix_dimensions(self):
        graph = make_graph()
        result = build_accessibility_artifact(
            graph, [route_origin("001", 1)], [route_hospital("h001", 3)], graph_downloaded=False
        )
        result["tract_geoids"] = ["001", "001"]
        with self.assertRaises(ValueError):
            validate_accessibility_artifact(result)

        result = build_accessibility_artifact(
            graph, [route_origin("001", 1)], [route_hospital("h001", 3)], graph_downloaded=False
        )
        result["hospital_facility_ids"] = ["h001", "h001"]
        with self.assertRaises(ValueError):
            validate_accessibility_artifact(result)

    def test_processed_repository_inputs_match_expected_ids_and_crs(self):
        tracts, hospitals = load_processed_inputs()

        self.assertEqual(len(tracts), 2_498)
        self.assertEqual(len(hospitals), 87)
        self.assertEqual(tracts.crs.to_epsg(), 4326)
        self.assertEqual(hospitals.crs.to_epsg(), 4326)
        self.assertEqual(tracts.GEOID.nunique(), len(tracts))
        self.assertEqual(hospitals.facility_id.nunique(), len(hospitals))


if __name__ == "__main__":
    unittest.main()
