"""Small directed graphs with independently derived travel times."""

import unittest

from app import road_accessibility as routing


def osm_fixture():
    return {
        "elements": [
            {"type": "node", "id": 1, "lat": 34.0, "lon": -118.5},
            {"type": "node", "id": 2, "lat": 34.001, "lon": -118.5},
            {"type": "node", "id": 3, "lat": 34.002, "lon": -118.5},
            {"type": "way", "id": 10, "nodes": [1, 2, 3],
             "tags": {"highway": "primary", "name": "Main Road", "oneway": "yes", "maxspeed": "30 mph"}},
        ]
    }


class RoadAccessibilityTests(unittest.TestCase):
    def test_osm_oneway_does_not_create_a_reverse_route(self):
        graph = routing.build_road_graph(osm_fixture())
        toward_three = routing.nearest_hospital_paths(graph, {3: "hospital"})
        toward_one = routing.nearest_hospital_paths(graph, {1: "hospital"})
        self.assertGreater(toward_three[1].seconds, 0)
        self.assertNotIn(3, toward_one)

    def test_negative_oneway_reverses_the_listed_nodes(self):
        data = osm_fixture()
        data["elements"][-1]["tags"]["oneway"] = "-1"
        graph = routing.build_road_graph(data)
        paths = routing.nearest_hospital_paths(graph, {1: "hospital"})
        self.assertIn(3, paths)
        self.assertNotIn(1, routing.nearest_hospital_paths(graph, {3: "hospital"}))

    def test_closure_changes_the_nearest_hospital_and_retains_parallel_edges(self):
        graph = routing.RoadGraph(
            nodes={1: (-118.5, 34.0), 2: (-118.49, 34.0), 3: (-118.48, 34.0)},
            edges={
                "fast": routing.RoadEdge(1, 2, 10, "Main", "primary", 100, 60),
                "parallel": routing.RoadEdge(1, 2, 11, "Service", "residential", 100, 180),
                "alternative": routing.RoadEdge(1, 3, 12, "Other", "primary", 200, 120),
            },
        )
        baseline = routing.nearest_hospital_paths(graph, {2: "A", 3: "B"})
        changed = routing.nearest_hospital_paths(graph, {2: "A", 3: "B"}, {"fast"})
        self.assertEqual((baseline[1].seconds, baseline[1].facility_id), (60, "A"))
        self.assertEqual((changed[1].seconds, changed[1].facility_id), (120, "B"))
        self.assertEqual(routing.route_edge_ids(graph, 1, changed), ["alternative"])
        remaining = routing.nearest_hospital_paths(graph, {2: "A"}, {"fast"})
        self.assertEqual(remaining[1].seconds, 180)

    def test_new_disconnection_is_separate_from_baseline_unreachable(self):
        origins = [
            {"geoid": "block-a", "node_id": 1, "population": 10, "adult_population": 8, "asthma_prevalence": 12.5},
            {"geoid": "block-b", "node_id": 2, "population": 5, "adult_population": 4, "asthma_prevalence": None},
        ]
        baseline = {1: routing.HospitalPath(60, "A", None)}
        result = routing.compare_origins(origins, baseline, {})
        self.assertEqual(result[0]["status"], "newly_unreachable")
        self.assertIsNone(result[0]["delay_minutes"])
        self.assertEqual(result[0]["estimated_adults_with_asthma"], 1)
        self.assertEqual(result[1]["status"], "baseline_unreachable")
        self.assertIsNone(result[1]["estimated_adults_with_asthma"])

    def test_reports_exact_minutes_and_rejects_population_or_monotonicity_errors(self):
        origin = {"geoid": "block", "node_id": 1, "population": 10, "adult_population": 8, "asthma_prevalence": 10}
        baseline = {1: routing.HospitalPath(60, "A", None)}
        scenario = {1: routing.HospitalPath(960, "B", None)}
        result = routing.compare_origins([origin], baseline, scenario)[0]
        self.assertEqual(result["delay_minutes"], 15)
        self.assertTrue(result["hospital_changed"])
        with self.assertRaises(ValueError):
            routing.compare_origins([{**origin, "adult_population": 11}], baseline, scenario)
        with self.assertRaises(ValueError):
            routing.compare_origins([origin], scenario, baseline)

    def test_unknown_closure_or_invalid_speed_is_rejected(self):
        graph = routing.build_road_graph(osm_fixture())
        with self.assertRaises(ValueError):
            routing.nearest_hospital_paths(graph, {3: "A"}, {"missing"})
        data = osm_fixture()
        data["elements"][-1]["tags"]["maxspeed"] = "0 mph"
        with self.assertRaises(ValueError):
            routing.build_road_graph(data)

    def test_corridor_closes_both_directions_only_between_named_intersections(self):
        graph = routing.RoadGraph(
            nodes={i: (-118.5 + i / 1000, 34.0) for i in range(1, 7)},
            edges={
                "a": routing.RoadEdge(1, 2, 1, "PCH", "trunk", 100, 10),
                "ar": routing.RoadEdge(2, 1, 1, "PCH", "trunk", 100, 10),
                "b": routing.RoadEdge(2, 3, 2, "PCH", "trunk", 100, 10),
                "br": routing.RoadEdge(3, 2, 2, "PCH", "trunk", 100, 10),
                "outside": routing.RoadEdge(3, 4, 3, "PCH", "trunk", 100, 10),
                "start": routing.RoadEdge(1, 5, 4, "Entrada", "residential", 100, 10),
                "end": routing.RoadEdge(3, 6, 5, "Malibu Canyon", "primary", 100, 10),
            },
        )
        actual = routing.match_corridor(graph, {"PCH"}, {"Entrada"}, {"Malibu Canyon"})
        self.assertEqual(actual, {"a", "ar", "b", "br"})
        with self.assertRaises(ValueError):
            routing.match_corridor(graph, {"PCH"}, {"Unknown"}, {"Malibu Canyon"})

    def test_southbound_gate_does_not_remove_northbound_or_entire_road(self):
        graph = routing.RoadGraph(
            nodes={1: (-118.5, 34.02), 2: (-118.5, 34.01), 3: (-118.5, 34), 4: (-118.49, 34.01)},
            edges={
                "a": routing.RoadEdge(1, 2, 1, "Canyon", "primary", 100, 10),
                "ar": routing.RoadEdge(2, 1, 1, "Canyon", "primary", 100, 10),
                "b": routing.RoadEdge(2, 3, 2, "Canyon", "primary", 100, 10),
                "br": routing.RoadEdge(3, 2, 2, "Canyon", "primary", 100, 10),
                "cross": routing.RoadEdge(2, 4, 3, "Mulholland", "secondary", 100, 10),
            },
        )
        self.assertEqual(routing.match_southbound_gate(graph, {"Canyon"}, {"Mulholland"}), {"b"})

    def test_corridor_includes_a_divided_carriageway_but_not_a_nearby_different_road(self):
        graph = routing.RoadGraph(
            nodes={1: (-118.5, 34), 2: (-118.499, 34), 3: (-118.498, 34), 4: (-118.4999, 34.0001), 5: (-118.4981, 34.0001), 6: (-118.5, 34.001), 7: (-118.498, 34.001)},
            edges={
                "main-a": routing.RoadEdge(1, 2, 1, "PCH", "trunk", 100, 10),
                "main-b": routing.RoadEdge(2, 3, 2, "PCH", "trunk", 100, 10),
                "divided": routing.RoadEdge(5, 4, 3, "PCH", "trunk", 180, 18),
                "nearby": routing.RoadEdge(4, 5, 4, "Other Road", "residential", 180, 18),
                "start": routing.RoadEdge(1, 6, 5, "Entrada", "residential", 100, 10),
                "end": routing.RoadEdge(3, 7, 6, "Malibu Canyon", "primary", 100, 10),
            },
        )
        self.assertEqual(routing.match_corridor(graph, {"PCH"}, {"Entrada"}, {"Malibu Canyon"}), {"main-a", "main-b", "divided"})


if __name__ == "__main__":
    unittest.main()
