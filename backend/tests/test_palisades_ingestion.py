"""Real file formats on tiny, hand-checked fixtures; no network requests."""

from pathlib import Path
import tempfile
import unittest
import zipfile

from app import palisades_ingestion as ingestion


class PalisadesIngestionTests(unittest.TestCase):
    def test_census_joins_adults_by_logrecno_not_row_order(self):
        records = []
        for logrecno, geoid, population, lon in [("0000001", "060378001011000", 10, -118.6), ("0000002", "060378001011001", 20, -118.59)]:
            row = [b""] * 97
            for column, value in {0: "PLST", 1: "CA", 2: "750", 7: logrecno, 9: geoid, 12: "06", 14: "037", 90: str(population), 92: "+34.1000000", 93: str(lon)}.items():
                row[column] = value.encode("ascii")
            row[87] = b"A name with \xf1"
            records.append(b"|".join(row) + b"\n")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "census.zip"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("cageo2020.pl", b"".join(records))
                z.writestr("ca000022020.pl", "PLST|CA|000|02|0000002|15\nPLST|CA|000|02|0000001|8\n")
            rows = ingestion.read_census_blocks(path, (-118.7, 34, -118.5, 34.2))
            self.assertEqual([(r["geoid"], r["population"], r["adult_population"]) for r in rows], [("060378001011000", 10, 8), ("060378001011001", 20, 15)])

    def test_missing_or_impossible_adult_count_is_not_filled_with_zero(self):
        row = [""] * 97
        for column, value in {2: "750", 7: "1", 9: "060378001011000", 12: "06", 14: "037", 90: "10", 92: "34.1", 93: "-118.6"}.items():
            row[column] = value
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "census.zip"
            for adult_data in ["", "PLST|CA|000|02|1|11\n"]:
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr("cageo2020.pl", "|".join(row) + "\n")
                    z.writestr("ca000022020.pl", adult_data)
                with self.assertRaises(ValueError):
                    ingestion.read_census_blocks(path, (-118.7, 34, -118.5, 34.2))

    def test_places_keeps_missing_prevalence_and_rejects_duplicates(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "places.csv"
            path.write_text("tractfips,casthma_crudeprev\n06037800101,10.5\n06037800200,\n")
            self.assertEqual(ingestion.read_places(path), {"06037800101": 10.5, "06037800200": None})
            path.write_text("tractfips,casthma_crudeprev\n06037800101,10\n06037800101,20\n")
            with self.assertRaises(ValueError):
                ingestion.read_places(path)

    def test_threshold_summary_separates_disconnection_and_missing_asthma(self):
        rows = [
            {"status": "reachable", "delay_minutes": 15, "population": 10, "adult_population": 8, "estimated_adults_with_asthma": 1, "hospital_changed": True},
            {"status": "newly_unreachable", "delay_minutes": None, "population": 20, "adult_population": 15, "estimated_adults_with_asthma": None, "hospital_changed": False},
            {"status": "baseline_unreachable", "delay_minutes": None, "population": 5, "adult_population": 4, "estimated_adults_with_asthma": .5, "hospital_changed": False},
        ]
        summary = ingestion.summarize(rows, 15)
        self.assertEqual(summary["delayed_population"], 10)
        self.assertEqual(summary["delayed_estimated_adults_with_asthma"], 1)
        self.assertEqual(summary["newly_unreachable_population"], 20)
        self.assertEqual(summary["baseline_unreachable_population"], 5)
        self.assertEqual(summary["asthma_missing_population"], 20)
        self.assertEqual(summary["changed_hospital_population"], 10)
        self.assertIsNone(summary["newly_unreachable_estimated_adults_with_asthma"])

    def test_incomplete_delayed_asthma_estimate_is_not_reported_as_zero(self):
        rows = [{"status": "reachable", "delay_minutes": 16, "population": 10, "adult_population": 8, "estimated_adults_with_asthma": None, "hospital_changed": False}]
        summary = ingestion.summarize(rows)
        self.assertIsNone(summary["delayed_estimated_adults_with_asthma"])
        self.assertEqual(summary["delayed_asthma_missing_population"], 10)


if __name__ == "__main__":
    unittest.main()
