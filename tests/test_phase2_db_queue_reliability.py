"""Phase 2 reliability, encrypted backup/restore, Redis auth, and failure-injection tests."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app import create_app
from backend.config import Config, build_authenticated_redis_url
from backend.database.db import (
    checkpoint_wal,
    close_engine,
    get_db_session,
    get_engine,
    init_database,
)
from backend.database.models import Claim, ProcessingTask, User
from backend.services.queue.manager import RedisTaskBroker, TaskManager, queue_manager
from backend.services.tasks.claim_tasks import _claim_task_for_execution
from scripts.backup_database import (
    backup_sqlite_database,
    restore_sqlite_database,
    verify_backup,
)
from scripts.worker_healthcheck import is_redis_reachable


class FakeInMemoryRedisClient:
    """Minimal in-memory Redis mock supporting list queues, blmove, auth ping, and crash simulation."""

    def __init__(self, healthy: bool = True):
        self.healthy = healthy
        self.lists: dict[str, list[bytes]] = {}
        self.ping_calls = 0

    def ping(self):
        self.ping_calls += 1
        if not self.healthy:
            raise ConnectionError("Simulated Redis outage")
        return True

    def rpush(self, key: str, value):
        if not self.healthy:
            raise ConnectionError("Simulated Redis outage on RPUSH")
        raw = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        self.lists.setdefault(key, []).append(raw)
        return len(self.lists[key])

    def lrange(self, key: str, start: int, end: int):
        if not self.healthy:
            raise ConnectionError("Simulated Redis outage on LRANGE")
        items = self.lists.get(key, [])
        if end == -1:
            return list(items[start:])
        return list(items[start : end + 1])

    def llen(self, key: str) -> int:
        if not self.healthy:
            raise ConnectionError("Simulated Redis outage on LLEN")
        return len(self.lists.get(key, []))

    def blmove(self, src_key: str, dst_key: str, timeout: int = 1, src: str = "LEFT", dest: str = "RIGHT", **kwargs):
        if not self.healthy:
            raise ConnectionError("Simulated Redis outage on BLMOVE")
        q = self.lists.setdefault(src_key, [])
        if not q:
            return None
        val = q.pop(0)
        self.lists.setdefault(dst_key, []).append(val)
        return val

    def lrem(self, key: str, count: int, value) -> int:
        if not self.healthy:
            raise ConnectionError("Simulated Redis outage on LREM")
        raw = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        items = self.lists.get(key, [])
        if raw in items:
            items.remove(raw)
            return 1
        return 0


class Phase2DatabaseAndQueueReliabilityTests(unittest.TestCase):
    """Covers SQLite WAL, encrypted backups, verified restore, Redis auth, and queue recovery."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="claimsense_phase2_")
        self.tmp = Path(self.test_dir)
        self.db_path = self.tmp / "phase2.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"
        self.upload_dir = self.tmp / "uploads"
        self.reports_dir = self.tmp / "reports"
        self.backup_dir = self.tmp / "backups"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

        self._orig_wal = os.environ.get("SQLITE_WAL_MODE")
        os.environ["SQLITE_WAL_MODE"] = "true"

        self._orig_queue_type = Config.QUEUE_BROKER_TYPE
        self._orig_redis_broker = queue_manager.redis_broker
        init_database(self.db_uri, create_schema=True)

    def tearDown(self):
        queue_manager.redis_broker = self._orig_redis_broker
        Config.QUEUE_BROKER_TYPE = self._orig_queue_type
        if self._orig_wal is None:
            os.environ.pop("SQLITE_WAL_MODE", None)
        else:
            os.environ["SQLITE_WAL_MODE"] = self._orig_wal
        close_engine()
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _seed_user_and_claim(self, claim_id: str = "CLM-20261213-P201") -> tuple[int, str]:
        with get_db_session() as db:
            user = db.query(User).filter_by(username="phase2_owner").first()
            if not user:
                user = User(
                    username="phase2_owner",
                    email="phase2@claimsense.test",
                    full_name="Phase 2 Owner",
                    role="user",
                    is_active=True,
                )
                user.set_password("StrongPass123!")
                db.add(user)
                db.flush()

            claim = Claim(
                claim_id=claim_id,
                user_id=user.id,
                claimant_name="Phase 2 Owner",
                policy_number="POL-2026-PH02",
                vehicle_number="KA-05-PH-0002",
                accident_date="2026-12-01",
                claim_description="Testing durable SQLite WAL and queue reliability.",
                status="PENDING_ANALYSIS",
            )
            db.add(claim)
            db.commit()
            return user.id, claim_id

    # 1. SQLite WAL mode, busy_timeout, foreign keys, and checkpointing
    def test_01_sqlite_wal_pragmas_and_checkpoint(self):
        engine = get_engine()
        with engine.connect() as conn:
            mode = conn.exec_driver_sql("PRAGMA journal_mode").scalar()
            fk = conn.exec_driver_sql("PRAGMA foreign_keys").scalar()
            busy = conn.exec_driver_sql("PRAGMA busy_timeout").scalar()
        self.assertEqual(str(mode).upper(), "WAL")
        self.assertEqual(fk, 1)
        self.assertGreaterEqual(int(busy), 5000)

        self._seed_user_and_claim("CLM-20261213-WAL1")
        self.assertTrue(checkpoint_wal(engine=engine, mode="PASSIVE"))

        # Custom busy timeout override (as configured in production docker-compose)
        orig_busy = os.environ.get("SQLITE_BUSY_TIMEOUT_MS")
        os.environ["SQLITE_BUSY_TIMEOUT_MS"] = "15000"
        try:
            init_database(self.db_uri, create_schema=False)
            with get_engine().connect() as conn:
                self.assertEqual(int(conn.exec_driver_sql("PRAGMA busy_timeout").scalar()), 15000)
        finally:
            if orig_busy is None:
                os.environ.pop("SQLITE_BUSY_TIMEOUT_MS", None)
            else:
                os.environ["SQLITE_BUSY_TIMEOUT_MS"] = orig_busy

    # 2. Backup integrity, checksum verification, safety snapshot, and restore
    def test_02_backup_verify_tamper_detection_and_restore(self):
        user_id, claim_id = self._seed_user_and_claim("CLM-20261213-BAK1")
        checkpoint_wal(mode="TRUNCATE")

        ok, backup_path, sha_digest = backup_sqlite_database(
            source_db_path=self.db_path,
            backup_dir=self.backup_dir,
            retention_days=30,
        )
        self.assertTrue(ok)
        self.assertIsNotNone(backup_path)
        self.assertTrue(backup_path.exists())
        self.assertTrue(sha_digest and len(sha_digest) == 64)
        self.assertTrue(verify_backup(backup_path, required_tables=("users", "claims", "processing_tasks")))

        # Checksum tamper detection fails closed
        sha_file = backup_path.with_name(f"{backup_path.name}.sha256")
        original_sha = sha_file.read_text(encoding="utf-8")
        sha_file.write_text(("0" * 64) + f"  {backup_path.name}\n", encoding="utf-8")
        self.assertFalse(verify_backup(backup_path))
        self.assertFalse(restore_sqlite_database(backup_path, self.db_path))
        sha_file.write_text(original_sha, encoding="utf-8")

        # Mutate live database (delete claim & add unwanted marker) then restore
        with get_db_session() as db:
            db.query(Claim).filter_by(claim_id=claim_id).delete()
            db.commit()
        close_engine()

        restored = restore_sqlite_database(
            backup_path=backup_path,
            target_db_path=self.db_path,
            create_safety_backup=True,
        )
        self.assertTrue(restored)

        # Verify pre-restore safety snapshot exists alongside target
        safety_files = list(self.db_path.parent.glob(f"{self.db_path.stem}.pre_restore_*.db"))
        self.assertEqual(len(safety_files), 1)

        # Re-open restored DB and confirm original claim row survived
        init_database(self.db_uri, create_schema=False)
        with get_db_session() as db:
            restored_claim = db.query(Claim).filter_by(claim_id=claim_id).first()
            self.assertIsNotNone(restored_claim)
            self.assertEqual(restored_claim.user_id, user_id)

    # 3. Encrypted AES-256 backup & restore + wrong-passphrase rejection + CLI --force guard
    def test_03_encrypted_backup_and_verified_restore(self):
        _, claim_id = self._seed_user_and_claim("CLM-20261213-ENC1")
        passphrase = "VeryStrongBackupPassphrase#2026!"

        ok, enc_path, _ = backup_sqlite_database(
            source_db_path=self.db_path,
            backup_dir=self.backup_dir,
            retention_days=30,
            encrypt=True,
            passphrase=passphrase,
        )
        self.assertTrue(ok)
        self.assertTrue(enc_path.name.endswith(".db.enc"))
        self.assertTrue(enc_path.exists())
        # Plaintext DB copy must NOT remain in backup_dir
        self.assertEqual(list(self.backup_dir.glob("*.db")), [])

        # Wrong passphrase must fail verification and restore
        self.assertFalse(verify_backup(enc_path, passphrase="WrongPassphrase123!"))
        restore_target = self.tmp / "restored_from_enc.db"
        self.assertFalse(restore_sqlite_database(enc_path, restore_target, passphrase="WrongPassphrase123!"))
        self.assertFalse(restore_target.exists())

        # Correct passphrase succeeds into fresh target
        self.assertTrue(verify_backup(enc_path, passphrase=passphrase, required_tables=("users", "claims")))
        self.assertTrue(restore_sqlite_database(enc_path, restore_target, passphrase=passphrase))

        conn = sqlite3.connect(str(restore_target))
        try:
            row = conn.execute("SELECT claim_id FROM claims WHERE claim_id = ?", (claim_id,)).fetchone()
            self.assertEqual(row[0], claim_id)
        finally:
            conn.close()

        # CLI --restore refuses overwrite without --force, succeeds with --force
        env = os.environ.copy()
        env["BACKUP_ENCRYPTION_KEY"] = passphrase
        no_force = subprocess.run(
            [
                sys.executable,
                str(ROOT_DIR / "scripts" / "backup_database.py"),
                "--restore",
                str(enc_path),
                "--target",
                str(restore_target),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(no_force.returncode, 0)

        with_force = subprocess.run(
            [
                sys.executable,
                str(ROOT_DIR / "scripts" / "backup_database.py"),
                "--restore",
                str(enc_path),
                "--target",
                str(restore_target),
                "--force",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(with_force.returncode, 0, with_force.stderr)

    # 4. Redis password injection, fail-closed prod validation, and sanitized healthcheck
    def test_04_redis_authentication_config_app_and_healthcheck(self):
        auth_url = build_authenticated_redis_url("redis://redis:6379/0", "S3cr3t#Pass!")
        self.assertEqual(auth_url, "redis://:S3cr3t%23Pass%21@redis:6379/0")
        # Already authenticated URL stays untouched
        self.assertEqual(
            build_authenticated_redis_url("redis://:existing@redis:6379/0", "other"),
            "redis://:existing@redis:6379/0",
        )

        # Strict production mode without Redis password must fail closed
        class ProdNoRedisPwConfig(Config):
            TESTING = False
            IS_PRODUCTION = True
            SECRET_KEY = "prod-secret-key-at-least-32-chars!"
            UPLOAD_FOLDER = self.upload_dir
            REPORTS_FOLDER = self.reports_dir
            DATA_FOLDER = self.tmp / "data"
            DATABASE_PATH = self.db_path
            SQLALCHEMY_DATABASE_URI = self.db_uri
            QUEUE_BROKER_TYPE = "redis"
            REDIS_URL = "redis://redis:6379/0"
            REDIS_PASSWORD = ""

        with self.assertRaises(RuntimeError):
            create_app(ProdNoRedisPwConfig)

        class ProdStrongRedisPwConfig(ProdNoRedisPwConfig):
            REDIS_PASSWORD = "StrongProductionRedisPassword123!"

        app = create_app(ProdStrongRedisPwConfig)
        self.assertIsNotNone(app)

        # Worker healthcheck forwards password and never leaks secrets on failure
        with patch("redis.Redis.from_url") as mock_from_url:
            mock_client = MagicMock()
            mock_client.ping.return_value = True
            mock_from_url.return_value = mock_client
            ok, msg = is_redis_reachable("redis://redis:6379/0", redis_password="SecretRedisPassword123")
            self.assertTrue(ok)
            self.assertEqual(msg, "redis ping ok")
            _, call_kwargs = mock_from_url.call_args
            self.assertEqual(call_kwargs.get("password"), "SecretRedisPassword123")

            mock_from_url.side_effect = RuntimeError("NOAUTH Authentication required for SecretRedisPassword123")
            fail_ok, fail_msg = is_redis_reachable("redis://redis:6379/0", redis_password="SecretRedisPassword123")
            self.assertFalse(fail_ok)
            self.assertNotIn("SecretRedisPassword123", fail_msg)

    # 5. Failure injection: Redis temporarily unavailable under strict Redis mode
    def test_05_failure_injection_redis_unavailable_no_silent_thread_fallback(self):
        user_id, claim_id = self._seed_user_and_claim("CLM-20261213-RED1")
        Config.QUEUE_BROKER_TYPE = "redis"

        fake_client = FakeInMemoryRedisClient(healthy=False)
        fake_broker = RedisTaskBroker.__new__(RedisTaskBroker)
        fake_broker.redis_url = "redis://:pass@redis:6379/0"
        fake_broker._client = fake_client
        queue_manager.redis_broker = fake_broker

        # Strict Redis mode must NOT silently fall back to ThreadedTaskBroker
        with patch.object(queue_manager.threaded_broker, "enqueue") as mock_thread:
            task, is_new = queue_manager.enqueue_claim_task(claim_id=claim_id, user_id=user_id, sync=False)
        mock_thread.assert_not_called()
        self.assertTrue(is_new)
        self.assertEqual(task.status, "FAILED")
        self.assertEqual(task.error_code, "ENQUEUE_FAILED")

        # Readiness endpoint reflects unhealthy Redis broker (503)
        class StrictRedisCfg(Config):
            TESTING = True
            SECRET_KEY = "test-phase2-secret-key-at-least-32chars"
            UPLOAD_FOLDER = self.upload_dir
            REPORTS_FOLDER = self.reports_dir
            DATA_FOLDER = self.tmp / "data"
            DATABASE_PATH = self.db_path
            SQLALCHEMY_DATABASE_URI = self.db_uri
            QUEUE_BROKER_TYPE = "redis"

        app = create_app(StrictRedisCfg)
        ready_down = app.test_client().get("/api/health/ready")
        self.assertEqual(ready_down.status_code, 503)
        self.assertFalse(ready_down.get_json()["checks"]["task_queue"])

        # Redis comes back online -> retry succeeds & pushes payload cleanly
        fake_client.healthy = True
        fake_broker._client = fake_client
        task2, is_new2 = queue_manager.enqueue_claim_task(
            claim_id=claim_id,
            user_id=user_id,
            sync=False,
            invalidate_stale_state=True,
        )
        self.assertTrue(is_new2)
        self.assertEqual(task2.status, "QUEUED")
        self.assertEqual(fake_broker.get_queue_depth(), 1)

    # 6. Failure injection: worker crash recovery, orphaned queued job recovery, and retry exhaustion
    def test_06_failure_injection_worker_interruption_and_recovery(self):
        user_id, claim_id = self._seed_user_and_claim("CLM-20261213-WRK1")
        Config.QUEUE_BROKER_TYPE = "redis"

        fake_client = FakeInMemoryRedisClient(healthy=True)
        fake_broker = RedisTaskBroker.__new__(RedisTaskBroker)
        fake_broker.redis_url = "redis://:pass@redis:6379/0"
        fake_broker._client = fake_client
        queue_manager.redis_broker = fake_broker

        # A. Task popped via blmove into PROCESSING_KEY then worker died before DB claim
        orphan_tid = "task-orphan-pop01"
        stale_ts = datetime.now(timezone.utc) - timedelta(seconds=600)
        with get_db_session() as db:
            db.add(
                ProcessingTask(
                    task_id=orphan_tid,
                    claim_id=claim_id,
                    user_id=user_id,
                    status="QUEUED",
                    current_stage="INTAKE",
                    retry_count=0,
                    max_retries=2,
                    created_at=stale_ts,
                    updated_at=stale_ts,
                )
            )
            db.commit()

        fake_client.rpush(
            RedisTaskBroker.PROCESSING_KEY,
            json.dumps({"task_id": orphan_tid, "claim_id": claim_id}),
        )
        requeued = fake_broker.requeue_orphaned_processing_entries({orphan_tid})
        self.assertEqual(requeued, 1)
        self.assertEqual(fake_client.llen(RedisTaskBroker.PROCESSING_KEY), 0)
        self.assertEqual(fake_client.llen(RedisTaskBroker.QUEUE_KEY), 1)

        # B. Stale PROCESSING task past timeout -> recovered on retry, then fails after max_retries
        fake_client.lists.clear()
        with get_db_session() as db:
            t = db.query(ProcessingTask).filter_by(task_id=orphan_tid).first()
            t.status = "PROCESSING"
            t.retry_count = 0
            t.max_retries = 1
            t.updated_at = stale_ts
            db.commit()

        rec1 = queue_manager.recover_stale_tasks(timeout_seconds=300)
        self.assertEqual(rec1, 1)
        with get_db_session() as db:
            t = db.query(ProcessingTask).filter_by(task_id=orphan_tid).first()
            self.assertEqual(t.status, "QUEUED")
            self.assertEqual(t.retry_count, 1)
        self.assertEqual(fake_client.llen(RedisTaskBroker.QUEUE_KEY), 1)

        # Second timeout exhausts max_retries=1 -> deterministic FAILED / TASK_TIMEOUT
        fake_client.lists.clear()
        with get_db_session() as db:
            t = db.query(ProcessingTask).filter_by(task_id=orphan_tid).first()
            t.status = "PROCESSING"
            t.updated_at = stale_ts
            db.commit()

        rec2 = queue_manager.recover_stale_tasks(timeout_seconds=300)
        self.assertEqual(rec2, 1)
        with get_db_session() as db:
            t = db.query(ProcessingTask).filter_by(task_id=orphan_tid).first()
            self.assertEqual(t.status, "FAILED")
            self.assertEqual(t.error_code, "TASK_TIMEOUT")

    # 7. Failure injection: app restart during queue activity & duplicate delivery protection
    def test_07_app_restart_idempotency_and_duplicate_delivery_guard(self):
        user_id, claim_id = self._seed_user_and_claim("CLM-20261213-DUP1")
        Config.QUEUE_BROKER_TYPE = "redis"

        fake_client = FakeInMemoryRedisClient(healthy=True)
        fake_broker = RedisTaskBroker.__new__(RedisTaskBroker)
        fake_broker.redis_url = "redis://:pass@redis:6379/0"
        fake_broker._client = fake_client
        queue_manager.redis_broker = fake_broker

        task1, is_new1 = queue_manager.enqueue_claim_task(claim_id=claim_id, user_id=user_id, sync=False)
        self.assertTrue(is_new1)
        self.assertEqual(fake_broker.get_queue_depth(), 1)

        # Simulate app process restart creating a fresh TaskManager while DB task is QUEUED/PROCESSING
        restarted_manager = object.__new__(TaskManager)
        restarted_manager._initialized = True
        restarted_manager.threaded_broker = queue_manager.threaded_broker
        restarted_manager.redis_broker = fake_broker

        dup_task, is_new_dup = restarted_manager.enqueue_claim_task(
            claim_id=claim_id,
            user_id=user_id,
            sync=False,
        )
        self.assertFalse(is_new_dup)
        self.assertEqual(dup_task.task_id, task1.task_id)
        self.assertEqual(fake_broker.get_queue_depth(), 1)

        # Atomic DB claim allows exactly one execution
        claimed_first, state_first = _claim_task_for_execution(task1.task_id, worker_id="worker-1")
        claimed_second, state_second = _claim_task_for_execution(task1.task_id, worker_id="worker-2")
        self.assertTrue(claimed_first)
        self.assertEqual(state_first, "QUEUED")
        self.assertFalse(claimed_second)
        self.assertIn("PROCESSING", state_second)

    # 8. Compose verification: Redis auth, persistence flags, and backup service presence
    def test_08_docker_compose_redis_auth_and_backup_configuration(self):
        compose_text = (ROOT_DIR / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn("--requirepass", compose_text)
        self.assertIn("--appendonly yes", compose_text)
        self.assertIn("--appendfsync everysec", compose_text)
        self.assertIn("REDISCLI_AUTH=", compose_text)
        self.assertIn("REDIS_PASSWORD=${REDIS_PASSWORD:?REDIS_PASSWORD must be set", compose_text)
        self.assertIn("backup:", compose_text)
        self.assertIn("scripts/backup_database.py", compose_text)


if __name__ == "__main__":
    unittest.main()
