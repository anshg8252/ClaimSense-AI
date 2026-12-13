"""Unit and integration tests for Phase 4 Monitoring and Observability."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import create_app
from backend.config import Config
from backend.database.db import close_engine, get_db_session, init_database
from backend.database.models import User
from backend.services.monitoring import (
    evaluate_health_alerts,
    get_backup_metrics,
    get_database_storage_metrics,
    get_disk_metrics,
    get_latency_stats,
    get_redis_metrics,
    record_api_request,
    reset_telemetry,
)
from backend.utils.logger import JsonFormatter, redact_sensitive_text
from scripts.monitor_stack import evaluate_host_alerts


class Phase4MonitoringTests(unittest.TestCase):
    """Verify lightweight telemetry, latency percentiles, log redaction, Compose rotation, and alerts."""

    def setUp(self):
        reset_telemetry()
        self.test_dir = tempfile.mkdtemp(prefix="claimsense_p4_mon_")
        self.tmp = Path(self.test_dir)
        self.db_path = self.tmp / "mon_test.db"
        self.upload_dir = self.tmp / "uploads"
        self.reports_dir = self.tmp / "reports"
        self.backup_dir = self.tmp / "backups"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        reset_telemetry()
        close_engine()
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _build_app(self):
        db_uri = f"sqlite:///{self.db_path.as_posix()}"

        class MonConfig(Config):
            TESTING = True
            SECRET_KEY = "phase4-monitoring-test-secret-32chars!"
            UPLOAD_FOLDER = self.upload_dir
            REPORTS_FOLDER = self.reports_dir
            BACKUP_FOLDER = self.backup_dir
            DATA_FOLDER = self.tmp / "data"
            DATABASE_PATH = self.db_path
            SQLALCHEMY_DATABASE_URI = db_uri
            RATELIMIT_ENABLED = False
            WTF_CSRF_ENABLED = False

        app = create_app(MonConfig)
        with app.app_context():
            init_database(db_uri, create_schema=True)
        return app

    def test_01_latency_ring_buffer_percentiles_and_error_counts(self):
        for val in (10.0, 20.0, 30.0, 40.0, 100.0):
            record_api_request(200, val)
        record_api_request(404, 15.0)
        record_api_request(500, 250.0)

        stats = get_latency_stats()
        self.assertEqual(stats["total_requests"], 7)
        self.assertEqual(stats["error_4xx"], 1)
        self.assertEqual(stats["error_5xx"], 1)
        self.assertEqual(stats["recent_5xx_5m"], 1)
        self.assertEqual(stats["max_ms"], 250.0)
        self.assertGreater(stats["p95_ms"], stats["p50_ms"])

    def test_02_metrics_endpoint_exposes_expanded_telemetry_to_assessor_and_adds_latency_header(self):
        app = self._build_app()
        with get_db_session() as db:
            assessor = User(
                username="mon_assessor",
                email="mon_assessor@claimsense.test",
                full_name="Monitoring Assessor",
                role="assessor",
                is_active=True,
            )
            assessor.set_password("StrongPass123!")
            db.add(assessor)
            db.commit()
            assessor_id = assessor.id

        # Create dummy backup file so backup metrics detect 1 encrypted archive
        (self.backup_dir / "claimsense_20261213_000000.db.enc").write_bytes(b"encrypted-stub")

        client = app.test_client()
        # Anonymous check blocked (401) while still recording latency header
        unauth = client.get("/api/health/metrics")
        self.assertEqual(unauth.status_code, 401)
        self.assertIn("X-Response-Time-Ms", unauth.headers)
        self.assertEqual(client.get("/api/health").status_code, 200)

        with client.session_transaction() as sess:
            sess["user_id"] = assessor_id
            sess["role"] = "assessor"

        res = client.get("/api/health/metrics")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        for key in ("database", "disk", "redis", "backups", "latency", "alerts", "queue", "cpu_percent", "memory_rss_mb"):
            self.assertIn(key, data)
        self.assertGreater(data["database"]["size_bytes"], 0)
        self.assertEqual(data["backups"]["encrypted_count"], 1)
        self.assertGreaterEqual(data["latency"]["total_requests"], 2)

    def test_03_alert_evaluation_triggers_on_thresholds(self):
        alerts = evaluate_health_alerts(
            queue_metrics={"active_broker": "redis", "broker_healthy": False, "queue_depth": 55, "task_counts": {"failed": 2}},
            redis_metrics={"configured": True, "healthy": False},
            disk_metrics={"used_percent": 91.5},
            db_metrics={"wal_size_mb": 70.0},
            backup_metrics={"count": 0, "latest_age_hours": None},
            latency_metrics={"recent_5xx_5m": 3, "p95_ms": 2500.0},
        )
        codes = {a["code"] for a in alerts}
        self.assertIn("REDIS_UNAVAILABLE", codes)
        self.assertIn("QUEUE_BACKLOG_CRITICAL", codes)
        self.assertIn("FAILED_TASKS_PRESENT", codes)
        self.assertIn("DISK_SPACE_CRITICAL", codes)
        self.assertIn("SQLITE_WAL_LARGE", codes)
        self.assertIn("NO_BACKUPS_FOUND", codes)
        self.assertIn("RECENT_API_5XX", codes)
        self.assertIn("HIGH_API_LATENCY", codes)

    def test_04_host_alert_evaluation_catches_restarts_and_unhealthy_containers(self):
        snap = {
            "containers": {
                "claimsense-app": {"present": True, "status": "running", "health": "healthy", "restart_count": 2},
                "claimsense-worker": {"present": True, "status": "running", "health": "unhealthy", "restart_count": 0},
            },
            "http": {"/api/health/ready": {"status_code": 503}},
            "runtime": {
                "storage_and_db": {"disk_used_pct": 85.0, "task_counts": {"FAILED": 1}, "backup_age_hours": 40.0},
                "redis": {"queue_depth": 12},
            },
        }
        alerts = evaluate_host_alerts(snap)
        codes = {a["code"] for a in alerts}
        self.assertIn("CONTAINER_RESTARTS_DETECTED", codes)
        self.assertIn("CONTAINER_UNHEALTHY", codes)
        self.assertIn("READINESS_FAILED", codes)
        self.assertIn("DISK_SPACE_HIGH", codes)
        self.assertIn("FAILED_TASKS_PRESENT", codes)
        self.assertIn("BACKUP_STALE_OR_MISSING", codes)
        self.assertIn("QUEUE_BACKLOG_HIGH", codes)

    def test_05_structured_log_redaction_strips_tokens_and_passwords(self):
        raw = (
            "Connecting redis://:MySecretRedisPass@redis:6379/0 "
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc "
            "password=TopSecretPassword123 csrf_token=tok999"
        )
        clean = redact_sensitive_text(raw)
        self.assertNotIn("MySecretRedisPass", clean)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", clean)
        self.assertNotIn("TopSecretPassword123", clean)
        self.assertNotIn("tok999", clean)

        import logging
        rec = logging.LogRecord("claimsense.test", logging.INFO, __file__, 10, raw, (), None)
        formatted = JsonFormatter().format(rec)
        parsed = json.loads(formatted)
        self.assertNotIn("MySecretRedisPass", parsed["message"])
        self.assertNotIn("TopSecretPassword123", parsed["message"])

    def test_06_compose_log_rotation_and_dashboard_assets_present(self):
        compose_text = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertGreaterEqual(compose_text.count('driver: "json-file"'), 5)
        self.assertGreaterEqual(compose_text.count('max-size: "10m"'), 5)
        self.assertGreaterEqual(compose_text.count('max-file: "5"'), 5)

        self.assertTrue((ROOT_DIR / "frontend" / "monitoring.html").exists())
        self.assertTrue((ROOT_DIR / "docs" / "MONITORING_GUIDE.md").exists())
        nginx_conf = (ROOT_DIR / "deploy" / "nginx" / "conf.d" / "claimsense.conf").read_text(encoding="utf-8")
        self.assertIn("monitoring\\.html", nginx_conf)


if __name__ == "__main__":
    unittest.main()
