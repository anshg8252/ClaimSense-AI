"""Focused Phase 1 Docker & Database Startup Reliability Tests."""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, inspect

from backend.app import create_app
from backend.config import Config
import backend.database.db as database
from backend.database.db import (
    close_engine,
    get_db_session,
    get_engine,
    init_database,
    is_database_initialized,
)
from backend.database.models import Base
from scripts.run_worker import run_worker_loop


class TestPhase1StartupReliability(unittest.TestCase):
    """Verifies atomic DB initialization, readiness fail-closed checks, and worker startup ordering."""

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="claimsense_p1_rel_"))
        self.db_path = self.temp_dir / "test_p1.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"
        self.uploads_dir = self.temp_dir / "uploads"
        self.reports_dir = self.temp_dir / "reports"
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        close_engine()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_mid_migration_failure_rolls_back_atomically_and_fails_closed(self):
        """A failure midway through _ensure_schema_migrations must roll back DDL and never mark DB ready."""
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                claim_id VARCHAR(32) NOT NULL UNIQUE,
                claimant_name VARCHAR(120) NOT NULL,
                policy_number VARCHAR(64) NOT NULL,
                vehicle_number VARCHAR(32) NOT NULL,
                accident_date VARCHAR(32) NOT NULL,
                claim_description TEXT NOT NULL,
                status VARCHAR(32) NOT NULL DEFAULT 'SUBMITTED'
            )
        """)
        conn.execute("""
            CREATE TABLE extracted_information (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                claim_id VARCHAR(32) NOT NULL
            )
        """)
        conn.commit()
        conn.close()

        real_inspect = database.inspect

        class FailingLateInspector:
            def __init__(self, target):
                self._inner = real_inspect(target)

            def get_table_names(self):
                return self._inner.get_table_names()

            def get_columns(self, table_name):
                if table_name == "extracted_information":
                    raise RuntimeError("simulated mid-migration failure")
                return self._inner.get_columns(table_name)

        with patch.object(database, "inspect", side_effect=lambda target: FailingLateInspector(target)):
            with self.assertRaises(RuntimeError) as ctx:
                init_database(self.db_uri, create_schema=True)
            self.assertIn("Database schema migration failed", str(ctx.exception))

        self.assertFalse(is_database_initialized())
        with self.assertRaises(RuntimeError):
            get_engine()
        with self.assertRaises(RuntimeError):
            with get_db_session():
                pass

        # Verify earlier claims ALTER TABLE was rolled back atomically on disk
        check_engine = create_engine(self.db_uri)
        try:
            claim_cols = {col["name"] for col in inspect(check_engine).get_columns("claims")}
            self.assertNotIn("final_verdict", claim_cols)
            self.assertNotIn("incident_location", claim_cols)
        finally:
            check_engine.dispose()

    def test_02_readiness_probe_rejects_uninitialized_or_partial_database(self):
        """GET /api/health/ready must return 503 if DB is closed/uninitialized or missing ORM tables."""
        class TestConfig(Config):
            TESTING = True
            SQLALCHEMY_DATABASE_URI = self.db_uri
            DATABASE_PATH = self.db_path
            UPLOAD_FOLDER = self.uploads_dir
            REPORTS_FOLDER = self.reports_dir
            DATA_FOLDER = self.temp_dir
            SECRET_KEY = "phase1-reliability-test-secret-key-32chars"

        app = create_app(TestConfig)
        client = app.test_client()

        res_ok = client.get("/api/health/ready")
        self.assertEqual(res_ok.status_code, 200)
        self.assertTrue(res_ok.get_json()["checks"]["database"])

        # Case A: Database engine closed / uninitialized
        close_engine()
        res_closed = client.get("/api/health/ready")
        self.assertEqual(res_closed.status_code, 503)
        data_closed = res_closed.get_json()
        self.assertFalse(data_closed["ready"])
        self.assertFalse(data_closed["checks"]["database"])

        # Case B: Missing required table in initialized DB
        init_database(self.db_uri, create_schema=True)
        with get_engine().begin() as conn:
            conn.exec_driver_sql("DROP TABLE processing_tasks")

        res_partial = client.get("/api/health/ready")
        self.assertEqual(res_partial.status_code, 503)
        data_partial = res_partial.get_json()
        self.assertFalse(data_partial["ready"])
        self.assertFalse(data_partial["checks"]["database"])
        self.assertEqual(data_partial["details"].get("database_status"), "unavailable")
        self.assertNotIn("database_error", data_partial["details"])

    def test_03_worker_skip_schema_init_requires_app_initialized_db_and_runs_no_ddl(self):
        """Worker with skip_schema_init=True fails closed on empty DB and executes zero DDL once ready."""
        orig_uri = Config.SQLALCHEMY_DATABASE_URI
        orig_db_path = Config.DATABASE_PATH
        try:
            Config.SQLALCHEMY_DATABASE_URI = self.db_uri
            Config.DATABASE_PATH = self.db_path

            # 1. Empty DB -> worker refuses to start
            with self.assertRaises(RuntimeError):
                run_worker_loop(
                    broker_type="threaded",
                    poll_interval=0.05,
                    single_run=True,
                    skip_schema_init=True,
                    schema_wait_seconds=0.1,
                )

            # 2. App initializes schema -> worker connects without running create_all or migrations
            init_database(self.db_uri, create_schema=True)
            close_engine()

            with patch.object(Base.metadata, "create_all", side_effect=AssertionError("worker ran create_all")), \
                 patch.object(database, "_ensure_schema_migrations", side_effect=AssertionError("worker ran migrations")):
                run_worker_loop(
                    broker_type="threaded",
                    poll_interval=0.05,
                    single_run=True,
                    skip_schema_init=True,
                    schema_wait_seconds=0.1,
                )
        finally:
            Config.SQLALCHEMY_DATABASE_URI = orig_uri
            Config.DATABASE_PATH = orig_db_path

    def test_04_compose_worker_waits_for_app_readiness_and_skips_schema_ddl(self):
        """docker-compose.yml must gate worker on app readiness (/api/health/ready) and pass --skip-schema-init."""
        compose_path = Path(__file__).resolve().parent.parent / "docker-compose.yml"
        compose_text = compose_path.read_text(encoding="utf-8")

        app_section = compose_text.split("\n  app:\n", 1)[1].split("\n  worker:\n", 1)[0]
        worker_section = compose_text.split("\n  worker:\n", 1)[1].split("\n  nginx:\n", 1)[0]

        self.assertIn("http://127.0.0.1:5001/api/health/ready", app_section)
        self.assertIn("redis:\n        condition: service_healthy", worker_section)
        self.assertIn("app:\n        condition: service_healthy", worker_section)
        self.assertIn("--skip-schema-init", worker_section)


if __name__ == "__main__":
    unittest.main()
