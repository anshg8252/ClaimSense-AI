"""Pluggable asynchronous task queue manager for ClaimSense AI (Phase 12).

Provides dual-engine task dispatching:
1. RedisTaskBroker: Redis list/queue protocol for containerized/Docker environments.
2. ThreadedTaskBroker: In-process ThreadPoolExecutor with persistent SQLite state for
   local Windows/macOS/Linux development and standalone test suites without external daemons.
"""
import concurrent.futures
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from backend.config import Config
from backend.database.db import get_db_session
from backend.database.models import ProcessingTask, Claim, Report
from backend.services.tasks.claim_tasks import execute_claim_processing_pipeline
from backend.utils.logger import setup_logger

logger = setup_logger("claimsense.queue")

_EXECUTOR: Optional[concurrent.futures.ThreadPoolExecutor] = None


class ThreadedTaskBroker:
    """In-process thread-pool executor broker with persistent SQLite task tracking."""

    def __init__(self, max_workers: int = 4):
        global _EXECUTOR
        if _EXECUTOR is None:
            _EXECUTOR = concurrent.futures.ThreadPoolExecutor(
                max_workers=max_workers,
                thread_name_prefix="ClaimSenseWorker",
            )
        self.executor = _EXECUTOR

    def enqueue(self, task_id: str, claim_id: str) -> bool:
        """Dispatches claim processing job to background worker thread."""
        try:
            self.executor.submit(
                execute_claim_processing_pipeline,
                claim_id=claim_id,
                task_id=task_id,
                worker_id="thread_worker_pool",
            )
            return True
        except Exception as exc:
            logger.error(f"Failed to submit task '{task_id}' to ThreadPoolExecutor: {exc}")
            return False

    def is_healthy(self) -> bool:
        return self.executor is not None and not self.executor._shutdown


class RedisTaskBroker:
    """Redis-backed task broker using Redis list / queue protocol."""

    QUEUE_KEY = "claimsense:tasks:claims"
    PROCESSING_KEY = "claimsense:tasks:processing"

    def __init__(self, redis_url: str):
        self.redis_url = redis_url
        self._client = None
        self._connect()

    def _connect(self):
        try:
            import redis
            self._client = redis.Redis.from_url(
                self.redis_url,
                socket_timeout=5.0,
                socket_connect_timeout=2.0,
            )
            self._client.ping()
        except Exception:
            self._client = None

    def is_healthy(self) -> bool:
        if not self._client:
            self._connect()
        if self._client:
            try:
                return bool(self._client.ping())
            except Exception:
                self._client = None
                return False
        return False

    def enqueue(self, task_id: str, claim_id: str) -> bool:
        if not self.is_healthy():
            return False
        payload = json.dumps({
            "task_id": task_id,
            "claim_id": claim_id,
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
        })
        try:
            self._client.rpush(self.QUEUE_KEY, payload)
            return True
        except Exception as exc:
            logger.error(f"Failed to push task '{task_id}' to Redis queue: {exc}")
            self._client = None
            return False

    def ack_task(self, raw_payload: bytes | str) -> bool:
        """Remove processed payload from Redis in-flight processing list."""
        if not self._client or raw_payload is None:
            return False
        try:
            return bool(self._client.lrem(self.PROCESSING_KEY, 1, raw_payload))
        except Exception as exc:
            logger.warning(f"Failed to acknowledge task in Redis processing list: {exc}")
            return False

    def list_known_task_ids(self) -> Optional[set[str]]:
        """Return task_ids currently queued or in-flight in Redis, or None if unavailable."""
        if not self.is_healthy():
            return None
        try:
            known: set[str] = set()
            for key in (self.QUEUE_KEY, self.PROCESSING_KEY):
                for raw in self._client.lrange(key, 0, -1):
                    try:
                        decoded = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                        obj = json.loads(decoded)
                        tid = obj.get("task_id")
                        if tid:
                            known.add(str(tid))
                    except Exception:
                        continue
            return known
        except Exception:
            return None

    def requeue_orphaned_processing_entries(self, active_db_queued_ids: set[str]) -> int:
        """Move any Redis in-flight entries for DB QUEUED tasks back to the main queue."""
        if not self.is_healthy() or not hasattr(self._client, "lrange"):
            return 0
        moved = 0
        try:
            entries = self._client.lrange(self.PROCESSING_KEY, 0, -1)
            for raw in entries:
                try:
                    decoded = raw.decode("utf-8") if isinstance(raw, bytes) else raw
                    obj = json.loads(decoded)
                    tid = obj.get("task_id")
                    if tid in active_db_queued_ids:
                        if self._client.lrem(self.PROCESSING_KEY, 1, raw):
                            self._client.rpush(self.QUEUE_KEY, raw)
                            moved += 1
                    elif tid is None:
                        self._client.lrem(self.PROCESSING_KEY, 1, raw)
                except Exception:
                    continue
        except Exception as exc:
            logger.warning(f"Redis processing-list reconciliation failed: {exc}")
        return moved

    def get_queue_depth(self) -> int:
        if self.is_healthy():
            try:
                return int(self._client.llen(self.QUEUE_KEY))
            except Exception:
                return 0
        return 0


class TaskManager:
    """Singleton task manager handling enqueueing, status polling, and broker selection."""

    _instance: Optional["TaskManager"] = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return

        self.threaded_broker = ThreadedTaskBroker(max_workers=4)
        self.redis_broker = None
        redis_url = getattr(Config, "REDIS_URL", "redis://localhost:6379/0")
        if redis_url:
            self.redis_broker = RedisTaskBroker(redis_url)
        self._enqueue_lock = threading.RLock()

        self._initialized = True

    def get_active_broker_name(self) -> str:
        """Determines active broker: strict 'redis' when requested, else auto/threaded."""
        broker_type = str(getattr(Config, "QUEUE_BROKER_TYPE", "auto")).strip().lower()
        if broker_type == "redis":
            return "redis"
        if broker_type in ("threaded", "sqlite"):
            return "threaded"
        if self.redis_broker and self.redis_broker.is_healthy():
            return "redis"
        return "threaded"

    def enqueue_claim_task(
        self,
        claim_id: str,
        user_id: Optional[int] = None,
        sync: bool = False,
        invalidate_stale_state: bool = False,
    ) -> Tuple[ProcessingTask, bool]:
        """Enqueues or synchronously executes a claim processing job.

        When `invalidate_stale_state=True` (used for retries), any prior persisted
        verdict and active audit report snapshots are invalidated atomically inside
        the same database commit that inserts the new `QUEUED` task—strictly before
        any background worker is dispatched.

        Returns:
            (ProcessingTask, is_newly_enqueued)
        """
        lock = getattr(self, "_enqueue_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._enqueue_lock = lock

        with lock:
            # 1. Idempotency Check & Atomic Pre-Dispatch Invalidation + Task Minting
            with get_db_session() as db:
                existing_task = (
                    db.query(ProcessingTask)
                    .filter(
                        ProcessingTask.claim_id == claim_id,
                        ProcessingTask.status.in_(["QUEUED", "PROCESSING"]),
                    )
                    .order_by(ProcessingTask.created_at.desc())
                    .first()
                )
                if existing_task:
                    logger.info(
                        f"Idempotent task match: Claim '{claim_id}' already has active task '{existing_task.task_id}'."
                    )
                    db.expunge(existing_task)
                    return existing_task, False

                if invalidate_stale_state:
                    claim_rec = db.query(Claim).filter_by(claim_id=claim_id).first()
                    if claim_rec:
                        claim_rec.final_verdict = None
                        claim_rec.decision_reason = None
                        claim_rec.fraud_risk_level = None
                        claim_rec.decision_timestamp = None
                        claim_rec.verdict_details = None
                    for rep in (
                        db.query(Report)
                        .filter_by(claim_id=claim_id, report_type="VERIFICATION_AUDIT", status="ACTIVE")
                        .all()
                    ):
                        rep.status = "SUPERSEDED"

                # 2. Mint new task record
                task_id = f"task-{uuid.uuid4().hex[:16]}"
                new_task = ProcessingTask(
                    task_id=task_id,
                    claim_id=claim_id,
                    user_id=user_id,
                    task_type="CLAIM_PIPELINE",
                    status="QUEUED",
                    current_stage="INTAKE",
                    progress_percent=5,
                    retry_count=0,
                    max_retries=getattr(Config, "TASK_MAX_RETRIES", 3),
                    created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                )
                db.add(new_task)
                db.commit()
                db.refresh(new_task)
                db.expunge(new_task)

            if sync:
                # Execute synchronously outside DB commit window (lock released below once sync not needed,
                # or skip holding lock during full synchronous pipeline).
                pass
            else:
                # 4. Asynchronous dispatching via active broker AFTER DB commit
                enqueued, dispatch_error = self._dispatch_task(task_id=task_id, claim_id=claim_id)
                if not enqueued:
                    err_msg = (
                        f"Failed to dispatch claim processing task to worker queue: {dispatch_error}"
                        if dispatch_error
                        else "Failed to dispatch claim processing task to any active worker queue."
                    )
                    failed_rec = self._mark_task_enqueue_failed(task_id=task_id, err_msg=err_msg)
                    if failed_rec is not None:
                        return failed_rec, True
                    new_task.status = "FAILED"
                    new_task.error_code = "ENQUEUE_FAILED"
                    new_task.error_message = err_msg
                    return new_task, True

                return new_task, True

        # 3. Synchronous execution if requested
        logger.info(f"Executing task '{task_id}' synchronously for claim '{claim_id}'.")
        execute_claim_processing_pipeline(claim_id=claim_id, task_id=task_id, worker_id="synchronous_direct")
        with get_db_session() as db:
            refreshed = db.query(ProcessingTask).filter_by(task_id=task_id).first()
            if refreshed:
                db.expunge(refreshed)
            return refreshed or new_task, True

    def get_task_status(self, claim_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves latest processing task state for a claim."""
        with get_db_session() as db:
            task = (
                db.query(ProcessingTask)
                .filter_by(claim_id=claim_id)
                .order_by(ProcessingTask.created_at.desc())
                .first()
            )
            if task:
                return task.to_dict()
        return None

    def get_queue_metrics(self) -> Dict[str, Any]:
        """Collects operational task queue telemetry."""
        counts = {"queued": 0, "processing": 0, "completed": 0, "failed": 0}
        with get_db_session() as db:
            try:
                for status_key in counts.keys():
                    counts[status_key] = (
                        db.query(ProcessingTask)
                        .filter(ProcessingTask.status == status_key.upper())
                        .count()
                    )
            except Exception:
                pass

        active_broker = self.get_active_broker_name()
        queue_depth = 0
        if active_broker == "redis":
            broker_healthy = bool(self.redis_broker and self.redis_broker.is_healthy())
            if broker_healthy:
                queue_depth = self.redis_broker.get_queue_depth()
        else:
            broker_healthy = bool(self.threaded_broker and self.threaded_broker.is_healthy())

        return {
            "active_broker": active_broker,
            "broker_healthy": broker_healthy,
            "queue_depth": queue_depth,
            "task_counts": counts,
        }

    def _dispatch_task(self, task_id: str, claim_id: str) -> Tuple[bool, Optional[str]]:
        """Dispatches an already-committed task through the active broker without silent downgrade in strict Redis mode."""
        active_broker = self.get_active_broker_name()
        broker_type = str(getattr(Config, "QUEUE_BROKER_TYPE", "auto")).strip().lower()
        enqueued = False
        dispatch_error: Optional[str] = None

        if active_broker == "redis":
            if not self.redis_broker:
                return False, "Redis broker is not configured."
            try:
                enqueued = bool(self.redis_broker.enqueue(task_id=task_id, claim_id=claim_id))
                if enqueued:
                    logger.info(f"Task '{task_id}' enqueued to Redis for claim '{claim_id}'.")
                else:
                    dispatch_error = "Redis broker is unavailable or rejected enqueue."
            except Exception as redis_exc:
                dispatch_error = str(redis_exc)
                logger.error(f"Redis dispatch exception for task '{task_id}': {redis_exc}")

            # Fail closed when QUEUE_BROKER_TYPE=redis rather than silently falling back to in-process threads
            if broker_type == "redis":
                return enqueued, dispatch_error

        if not enqueued:
            try:
                enqueued = bool(self.threaded_broker.enqueue(task_id=task_id, claim_id=claim_id))
                if enqueued:
                    logger.info(f"Task '{task_id}' enqueued to ThreadedBroker for claim '{claim_id}'.")
            except Exception as thread_exc:
                dispatch_error = str(thread_exc)
                logger.error(f"ThreadedBroker dispatch exception for task '{task_id}': {thread_exc}")

        return enqueued, dispatch_error

    def _mark_task_enqueue_failed(self, task_id: str, err_msg: str) -> Optional[ProcessingTask]:
        """Marks a committed task FAILED/ENQUEUE_FAILED when broker dispatch fails."""
        now_utc = datetime.now(timezone.utc)
        with get_db_session() as db:
            failed_rec = db.query(ProcessingTask).filter_by(task_id=task_id).first()
            if failed_rec:
                failed_rec.status = "FAILED"
                failed_rec.current_stage = "ENQUEUE_FAILED"
                failed_rec.error_code = "ENQUEUE_FAILED"
                failed_rec.error_message = err_msg
                failed_rec.completed_at = now_utc
                failed_rec.updated_at = now_utc
                db.commit()
                db.refresh(failed_rec)
                db.expunge(failed_rec)
                return failed_rec
        return None

    def recover_stale_tasks(self, timeout_seconds: int = 300) -> int:
        """Detects tasks stuck in PROCESSING past the timeout threshold and marks them FAILED or retries.

        Commits all database state transitions strictly BEFORE dispatching recovered tasks
        so workers never observe pre-commit PROCESSING state or run on DB commit failure.
        """
        lock = getattr(self, "_enqueue_lock", None)
        if lock is None:
            lock = threading.RLock()
            self._enqueue_lock = lock

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=timeout_seconds)
        recovered = 0
        to_dispatch: list[Tuple[str, str]] = []

        with lock:
            # Phase 1: Commit recovery transitions cleanly before any broker dispatch
            with get_db_session() as db:
                stale_tasks = (
                    db.query(ProcessingTask)
                    .filter(
                        ProcessingTask.status == "PROCESSING",
                        ProcessingTask.updated_at < cutoff,
                    )
                    .all()
                )
                for task in stale_tasks:
                    if task.retry_count < task.max_retries:
                        task.retry_count += 1
                        task.status = "QUEUED"
                        task.current_stage = "INTAKE"
                        task.error_code = None
                        task.error_message = (
                            f"Stale task auto-recovered on retry {task.retry_count}/{task.max_retries}"
                        )
                        task.updated_at = now
                        to_dispatch.append((task.task_id, task.claim_id))
                    else:
                        task.status = "FAILED"
                        task.error_code = "TASK_TIMEOUT"
                        task.error_message = (
                            f"Task exceeded processing timeout of {timeout_seconds}s without heartbeat."
                        )
                        task.completed_at = now
                        task.updated_at = now
                    recovered += 1

                # Also reconcile orphaned QUEUED tasks whose payload disappeared from Redis before DB claim
                if self.get_active_broker_name() == "redis" and self.redis_broker:
                    known_redis_ids = self.redis_broker.list_known_task_ids()
                    if known_redis_ids is not None:
                        orphaned_queued = (
                            db.query(ProcessingTask)
                            .filter(
                                ProcessingTask.status == "QUEUED",
                                ProcessingTask.updated_at < cutoff,
                            )
                            .all()
                        )
                        for q_task in orphaned_queued:
                            if q_task.task_id in known_redis_ids:
                                continue
                            if (q_task.retry_count or 0) < (q_task.max_retries or 3):
                                q_task.retry_count = (q_task.retry_count or 0) + 1
                                q_task.updated_at = now
                                q_task.error_message = (
                                    f"Orphaned queued task re-dispatched ({q_task.retry_count}/{q_task.max_retries})"
                                )
                                to_dispatch.append((q_task.task_id, q_task.claim_id))
                            else:
                                q_task.status = "FAILED"
                                q_task.error_code = "TASK_TIMEOUT"
                                q_task.error_message = (
                                    "Orphaned queued task exceeded retry budget before worker claim."
                                )
                                q_task.completed_at = now
                                q_task.updated_at = now
                            recovered += 1

                if recovered > 0:
                    db.commit()

            # Phase 2: Post-commit dispatch using consistent broker selection & failure handling
            for task_id, claim_id in to_dispatch:
                enqueued, dispatch_error = self._dispatch_task(task_id=task_id, claim_id=claim_id)
                if not enqueued:
                    err_msg = (
                        f"Recovered task failed to dispatch to worker queue: {dispatch_error}"
                        if dispatch_error
                        else "Recovered task failed to dispatch to any active worker queue."
                    )
                    self._mark_task_enqueue_failed(task_id=task_id, err_msg=err_msg)

        if recovered > 0:
            logger.info(f"Recovered {recovered} stale processing tasks.")
        return recovered


# Global singleton instance
queue_manager = TaskManager()
