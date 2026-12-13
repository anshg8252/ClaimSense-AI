#!/usr/bin/env python3
"""ClaimSense AI — Standalone Task Queue Worker Daemon (Phase 12).

Consumes background claims processing tasks from Redis or SQLite queues,
executes the multi-stage pipeline, updates task progression, and handles
graceful shutdown signals.
"""
import argparse
import json
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Add project root to sys.path
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from backend.config import Config
from backend.database.db import init_database, get_db_session
from backend.database.models import ProcessingTask
from backend.services.queue.manager import queue_manager, RedisTaskBroker
from backend.services.tasks.claim_tasks import execute_claim_processing_pipeline
from backend.utils.logger import setup_logger

logger = setup_logger("claimsense.worker")

RUNNING = True


def handle_shutdown(signum, frame):
    """Graceful shutdown signal trap."""
    global RUNNING
    sig_name = signal.Signals(signum).name if hasattr(signal, "Signals") else str(signum)
    logger.info(f"Received termination signal {sig_name}. Initiating graceful shutdown...")
    RUNNING = False


def run_worker_loop(
    broker_type: str = "auto",
    poll_interval: float = 1.0,
    single_run: bool = False,
    skip_schema_init: bool = False,
    schema_wait_seconds: float = 15.0,
):
    """Main worker execution loop."""
    global RUNNING
    logger.info(f"Starting ClaimSense AI Task Worker [Broker: {broker_type}, PID: {os.getpid()}]")

    # Register OS signal handlers (SIGINT and SIGTERM where supported)
    signal.signal(signal.SIGINT, handle_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_shutdown)

    # Initialize database connection (and schema unless owned by app service)
    db_uri = getattr(Config, "SQLALCHEMY_DATABASE_URI", "sqlite:///data/claimsense.db")
    if skip_schema_init:
        deadline = time.monotonic() + max(0.0, float(schema_wait_seconds))
        while True:
            try:
                init_database(db_uri, create_schema=False)
                break
            except Exception as exc:
                if not RUNNING or time.monotonic() >= deadline:
                    logger.error(f"Worker refused to start: initialized database schema unavailable ({exc}).")
                    raise
                time.sleep(min(0.5, max(0.05, deadline - time.monotonic())))
    else:
        init_database(db_uri, create_schema=True)

    redis_broker = None
    effective_mode = "sqlite"
    if broker_type == "redis":
        effective_mode = "redis"
        redis_broker = queue_manager.redis_broker
        if redis_broker and redis_broker.is_healthy():
            from backend.utils.logger import redact_url_credentials
            logger.info(
                f"Worker connected to Redis at {redact_url_credentials(Config.REDIS_URL)} "
                "(strict Redis mode; SQLite polling disabled)"
            )
        else:
            logger.error("Redis broker requested (--broker redis) but Redis is unreachable; SQLite polling will NOT run.")
    elif broker_type == "auto":
        candidate_redis = queue_manager.redis_broker
        if candidate_redis and candidate_redis.is_healthy():
            from backend.utils.logger import redact_url_credentials
            redis_broker = candidate_redis
            effective_mode = "redis"
            logger.info(
                f"Worker connected to Redis at {redact_url_credentials(Config.REDIS_URL)} "
                "(auto resolved to Redis mode)"
            )
        else:
            logger.warning("Redis is unreachable or not configured. Explicitly using SQLite DB-polling mode.")
            effective_mode = "sqlite"
    else:
        effective_mode = "sqlite"
        logger.info(f"Worker running in explicit SQLite DB-polling mode (--broker {broker_type}).")

    worker_id = f"worker-{os.getpid()}-{int(time.time())}"
    tasks_processed = 0

    if effective_mode == "redis" and redis_broker and redis_broker.is_healthy():
        try:
            with get_db_session() as db:
                queued_ids = {
                    row[0]
                    for row in db.query(ProcessingTask.task_id).filter_by(status="QUEUED").all()
                }
            requeued = redis_broker.requeue_orphaned_processing_entries(queued_ids)
            if requeued > 0:
                logger.info(f"Re-queued {requeued} abandoned Redis processing entries on worker startup.")
        except Exception as rec_err:
            logger.warning(f"Startup Redis processing-list reconciliation skipped: {rec_err}")

    try:
        while RUNNING:
            try:
                # 1. Recover stale tasks periodically
                if tasks_processed % 10 == 0:
                    recovered = queue_manager.recover_stale_tasks(
                        timeout_seconds=getattr(Config, "TASK_TIMEOUT_SECONDS", 300)
                    )
                    if recovered > 0:
                        logger.info(f"Worker recovered {recovered} stale tasks.")

                task_payload = None
                raw_processing_entry = None
                redis_checked = False

                # 2. Strict Redis mode: never fall through to SQLite polling on empty pop or connection errors
                if effective_mode == "redis":
                    if redis_broker and redis_broker.is_healthy():
                        client = redis_broker._client
                        if client:
                            redis_checked = True
                            try:
                                timeout_sec = int(max(1, min(2, poll_interval))) if RUNNING else 1
                                if hasattr(client, "blmove"):
                                    val = client.blmove(
                                        RedisTaskBroker.QUEUE_KEY,
                                        RedisTaskBroker.PROCESSING_KEY,
                                        timeout=timeout_sec,
                                        src="LEFT",
                                        dest="RIGHT",
                                    )
                                    if val is not None:
                                        raw_processing_entry = val
                                else:
                                    raw = client.blpop(RedisTaskBroker.QUEUE_KEY, timeout=int(max(1, poll_interval)))
                                    val = raw[1] if raw else None
                                if val is not None:
                                    try:
                                        task_payload = json.loads(val.decode("utf-8") if isinstance(val, bytes) else val)
                                    except Exception as parse_err:
                                        logger.error(f"Failed to parse Redis task JSON: {parse_err}")
                                        if raw_processing_entry is not None and hasattr(redis_broker, "ack_task"):
                                            redis_broker.ack_task(raw_processing_entry)
                                            raw_processing_entry = None
                            except Exception as redis_err:
                                logger.error(f"Redis pop connection error in Redis mode: {redis_err}")
                                redis_broker._client = None
                        else:
                            logger.error("Redis client handle unavailable in strict Redis mode; waiting for reconnect.")
                    else:
                        logger.error("Redis unreachable in strict Redis mode; skipping SQLite polling.")

                # 3. Explicit SQLite polling mode (only when effective_mode == 'sqlite')
                elif effective_mode == "sqlite":
                    with get_db_session() as db:
                        task_record = (
                            db.query(ProcessingTask)
                            .filter_by(status="QUEUED")
                            .order_by(ProcessingTask.created_at.asc())
                            .first()
                        )
                        if task_record:
                            task_payload = {
                                "task_id": task_record.task_id,
                                "claim_id": task_record.claim_id,
                            }

                # 4. Execute task if discovered
                if task_payload:
                    task_id = task_payload.get("task_id")
                    claim_id = task_payload.get("claim_id")
                    logger.info(f"Worker claimed task '{task_id}' for claim '{claim_id}'.")
                    try:
                        result = execute_claim_processing_pipeline(
                            claim_id=claim_id,
                            task_id=task_id,
                            worker_id=worker_id,
                        )
                    finally:
                        if raw_processing_entry is not None and redis_broker and hasattr(redis_broker, "ack_task"):
                            redis_broker.ack_task(raw_processing_entry)

                    tasks_processed += 1
                    outcome_lbl = (
                        result.get("status")
                        or result.get("observed_state")
                        or ("completed" if result.get("success") else "skipped_or_failed")
                    )
                    logger.info(f"Task '{task_id}' finished with status: {outcome_lbl}")

                    if single_run:
                        logger.info("Single-run flag active; exiting worker loop.")
                        break
                else:
                    if single_run:
                        logger.info("No queued tasks discovered in single-run mode; exiting.")
                        break
                    if not redis_checked:
                        time.sleep(poll_interval)

            except Exception as exc:
                logger.error(f"Unexpected worker loop exception: {exc}", exc_info=True)
                time.sleep(poll_interval)
    finally:
        try:
            from backend.database.db import checkpoint_wal
            checkpoint_wal(mode="PASSIVE")
        except Exception:
            pass

    logger.info(f"Worker shutdown cleanly. Total tasks processed: {tasks_processed}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ClaimSense AI Asynchronous Task Worker")
    parser.add_argument(
        "--broker",
        default="auto",
        choices=["auto", "redis", "threaded", "sqlite"],
        help="Task broker mode ('redis' = Redis only; 'threaded'/'sqlite' = SQLite DB polling)",
    )
    parser.add_argument("--interval", type=float, default=1.0, help="Poll interval in seconds")
    parser.add_argument("--single-run", action="store_true", help="Process at most one job then exit")
    parser.add_argument(
        "--skip-schema-init",
        action="store_true",
        help="Verify initialized DB schema without executing DDL (used when app owns schema initialization)",
    )
    parser.add_argument(
        "--schema-wait-seconds",
        type=float,
        default=15.0,
        help="Seconds to wait for initialized DB schema when --skip-schema-init is set",
    )
    args = parser.parse_args()

    try:
        run_worker_loop(
            broker_type=args.broker,
            poll_interval=args.interval,
            single_run=args.single_run,
            skip_schema_init=args.skip_schema_init,
            schema_wait_seconds=args.schema_wait_seconds,
        )
    finally:
        from backend.database.db import close_engine
        close_engine()
