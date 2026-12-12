"""Unit tests for ClaimSense AI health endpoint."""
import shutil
import tempfile
import unittest
from pathlib import Path

from backend.app import create_app
from backend.config import Config
from backend.database.db import close_engine


class HealthEndpointTestCase(unittest.TestCase):
    """Test health check route and app initialization."""

    def setUp(self):
        self._temp_dir = Path(tempfile.mkdtemp(prefix="claimsense_health_test_"))
        db_path = self._temp_dir / "health_test.db"

        class TestConfig(Config):
            TESTING = True
            DATABASE_PATH = db_path
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{db_path.as_posix()}"
            UPLOAD_FOLDER = self._temp_dir / "uploads"
            REPORTS_FOLDER = self._temp_dir / "reports"
            DATA_FOLDER = self._temp_dir / "data"

        self.app = create_app(TestConfig)
        self.client = self.app.test_client()

    def tearDown(self):
        close_engine()
        shutil.rmtree(self._temp_dir, ignore_errors=True)

    def test_health_check_status_code(self):
        """Ensure /api/health returns 200 OK."""
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)

    def test_health_check_payload(self):
        """Ensure /api/health contains expected fields."""
        response = self.client.get("/api/health")
        data = response.get_json()
        self.assertEqual(data.get("status"), "healthy")
        self.assertEqual(data.get("project"), "ClaimSense AI")
        self.assertIn("version", data)
        self.assertIn("phase", data)
        self.assertIn("timestamp", data)

    def test_frontend_index_route(self):
        """Ensure GET / returns index.html (200 OK)."""
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"ClaimSense AI", response.data)

    def test_404_handling(self):
        """Ensure nonexistent endpoint returns 404 JSON."""
        response = self.client.get("/api/nonexistent")
        self.assertEqual(response.status_code, 404)
        data = response.get_json()
        self.assertIn("error", data)


if __name__ == "__main__":
    unittest.main()
