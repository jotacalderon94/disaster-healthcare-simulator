import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.routes import accessibility
from app.main import app


class AccessibilityApiTests(unittest.TestCase):
    def test_registered_endpoint_serves_the_saved_result(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "result.json"
            path.write_text(json.dumps({"schema_version": 1, "summary": {"delayed_population": 123}}))
            with patch.object(accessibility, "RESULT_PATH", path):
                response = TestClient(app).get("/api/simulations/accessibility/palisades-20250108")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["summary"]["delayed_population"], 123)

    def test_missing_corrupt_or_wrong_version_artifacts_return_503(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "result.json"
            with patch.object(accessibility, "RESULT_PATH", path):
                self.assertEqual(TestClient(app).get("/api/simulations/accessibility/palisades-20250108").status_code, 503)
                for content in ["{", "[]", '{"schema_version": 2}']:
                    path.write_text(content)
                    self.assertEqual(TestClient(app).get("/api/simulations/accessibility/palisades-20250108").status_code, 503)


if __name__ == "__main__":
    unittest.main()
