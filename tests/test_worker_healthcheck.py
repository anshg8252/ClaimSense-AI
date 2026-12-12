"""Unit and configuration tests for the Docker worker healthcheck."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts.worker_healthcheck import (
    check_worker_health,
    is_redis_reachable,
    is_worker_process_alive,
)


class TestWorkerHealthcheck(unittest.TestCase):
    """Verifies non-HTTP worker healthcheck process, Redis, and Compose configuration."""

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="claimsense_worker_hc_"))
        self.proc_root = self.temp_dir / "proc"
        self.proc_root.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _add_proc(self, pid: int, args: list[str], state: str = "S") -> None:
        pdir = self.proc_root / str(pid)
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "cmdline").write_bytes(b"\x00".join(a.encode("utf-8") for a in args) + b"\x00")
        (pdir / "stat").write_text(f"{pid} (python) {state} 0 1 1 0 -1 0 0 0 0 0", encoding="utf-8")

    def test_01_worker_process_detected_when_running(self):
        self._add_proc(1, ["python", "scripts/run_worker.py", "--broker", "redis", "--skip-schema-init"], state="S")
        self._add_proc(99, ["python", "scripts/worker_healthcheck.py"], state="R")

        alive, detail = is_worker_process_alive(proc_root=self.proc_root, self_pid=99)
        self.assertTrue(alive)
        self.assertIn("pid=1", detail)

    def test_02_zombie_or_missing_worker_process_fails(self):
        self._add_proc(1, ["python", "scripts/run_worker.py", "--broker", "redis"], state="Z")
        alive, _ = is_worker_process_alive(proc_root=self.proc_root, self_pid=99)
        self.assertFalse(alive)

        empty_proc = self.temp_dir / "empty_proc"
        empty_proc.mkdir(parents=True, exist_ok=True)
        alive_empty, _ = is_worker_process_alive(proc_root=empty_proc, self_pid=99)
        self.assertFalse(alive_empty)

    def test_03_check_worker_health_verifies_redis_ping_in_redis_mode(self):
        self._add_proc(1, ["python", "scripts/run_worker.py", "--broker", "redis", "--skip-schema-init"], state="S")

        mock_client = MagicMock()
        mock_client.ping.return_value = True
        with patch("redis.Redis.from_url", return_value=mock_client) as mock_from_url:
            ok, msg = check_worker_health(
                proc_root=self.proc_root,
                self_pid=99,
                redis_url="redis://redis:6379/0",
                broker_type="redis",
            )
        self.assertTrue(ok)
        self.assertIn("redis ping ok", msg)
        mock_from_url.assert_called_once()

    def test_04_check_worker_health_fails_when_redis_unreachable(self):
        self._add_proc(1, ["python", "scripts/run_worker.py", "--broker", "redis", "--skip-schema-init"], state="S")

        with patch("redis.Redis.from_url", side_effect=ConnectionError("connection refused")):
            ok, msg = check_worker_health(
                proc_root=self.proc_root,
                self_pid=99,
                redis_url="redis://redis:6379/0",
                broker_type="redis",
            )
        self.assertFalse(ok)
        self.assertIn("redis ping failed", msg)

    def test_05_is_redis_reachable_handles_false_ping(self):
        mock_client = MagicMock()
        mock_client.ping.return_value = False
        with patch("redis.Redis.from_url", return_value=mock_client):
            ok, _ = is_redis_reachable("redis://redis:6379/0")
        self.assertFalse(ok)

    def test_06_compose_worker_healthcheck_does_not_use_http_5001(self):
        compose_path = Path(__file__).resolve().parent.parent / "docker-compose.yml"
        compose_text = compose_path.read_text(encoding="utf-8")

        app_section = compose_text.split("\n  app:\n", 1)[1].split("\n  worker:\n", 1)[0]
        worker_section = compose_text.split("\n  worker:\n", 1)[1].split("\n  nginx:\n", 1)[0]

        # App preserves its HTTP readiness healthcheck
        self.assertIn("http://127.0.0.1:5001/api/health/ready", app_section)

        # Worker overrides Dockerfile HEALTHCHECK with non-HTTP worker_healthcheck.py
        self.assertIn("healthcheck:", worker_section)
        self.assertIn("scripts/worker_healthcheck.py", worker_section)
        self.assertNotIn("5001", worker_section)
        self.assertNotIn("/api/health", worker_section)
        self.assertNotIn("curl", worker_section)
        self.assertIn("--broker\", \"redis\", \"--skip-schema-init\"", worker_section)
        self.assertIn("app:\n        condition: service_healthy", worker_section)
        self.assertIn("redis:\n        condition: service_healthy", worker_section)


if __name__ == "__main__":
    unittest.main()
