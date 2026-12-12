"""Health, readiness, liveness, and telemetry routes for ClaimSense AI (Production Hardened)."""
import os
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

<<<<<<< HEAD
from backend.database.db import (
    get_engine,
    get_db_session,
    is_database_initialized,
    verify_database_schema,
)
=======
from backend.database.db import get_engine, get_db_session
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89
from backend.database.models import Claim, User
from backend.services.queue.manager import queue_manager

health_bp = Blueprint("health", __name__)
_START_TIME = time.time()


@health_bp.route("/health", methods=["GET"])
def health_check():
    """Lightweight health-check endpoint returning system operational status."""
    return jsonify({
        "status": "healthy",
        "project": "ClaimSense AI",
        "description": "AI-Powered Insurance Claim Verification Decision-Support Prototype",
        "version": "1.0.0",
        "phase": "Phase 12 - Asynchronous Processing & Production Reliability",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "environment": current_app.config.get("FLASK_ENV", "development"),
    }), 200


@health_bp.route("/health/live", methods=["GET"])
def liveness_probe():
    """Lightweight Kubernetes / Docker liveness probe confirming process is responsive."""
    return jsonify({
        "status": "alive",
        "uptime_seconds": round(time.time() - _START_TIME, 2),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }), 200


@health_bp.route("/health/ready", methods=["GET"])
def readiness_probe():
    """Comprehensive readiness probe verifying DB, storage, and ML asset availability."""
    checks = {
        "database": False,
        "storage_uploads": False,
        "ml_model_present": False,
        "task_queue": False,
    }
    details = {}

<<<<<<< HEAD
    # 1. Database Connectivity, Schema Initialization & Journal Mode
    try:
        if not is_database_initialized():
            raise RuntimeError("Database initialization has not completed.")
        engine = get_engine()
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1")).scalar()
            if result != 1:
                raise RuntimeError("Database connectivity check returned unexpected scalar.")
=======
    # 1. Database Connectivity & Journal Mode
    try:
        engine = get_engine()
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1")).scalar()
            checks["database"] = (result == 1)
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89

            # Query journal mode for SQLite
            if str(engine.url).startswith("sqlite"):
                mode = conn.execute(text("PRAGMA journal_mode")).scalar()
                details["sqlite_journal_mode"] = str(mode).upper()
<<<<<<< HEAD
        verify_database_schema(engine)
        checks["database"] = True
=======
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89
    except Exception as exc:
        details["database_error"] = str(exc)

    # 2. Upload Storage Accessibility
    try:
        upload_folder = Path(current_app.config.get("UPLOAD_FOLDER", "uploads"))
        upload_folder.mkdir(parents=True, exist_ok=True)
        test_file = upload_folder / ".probe_check"
        test_file.write_text("ok", encoding="utf-8")
        test_file.unlink(missing_ok=True)
        checks["storage_uploads"] = True
    except Exception as exc:
        details["storage_error"] = str(exc)

    # 3. Model Weight Checkpoint
<<<<<<< HEAD
    base_dir = Path(current_app.config.get("BASE_DIR", "."))
    configured_rel = str(current_app.config.get("DAMAGE_MODEL_PATH", "models/phase5/best.pt")).strip()
    configured_path = Path(configured_rel)
    if not configured_path.is_absolute():
        configured_path = base_dir / configured_path
    fallback_phase5_path = base_dir / "models" / "phase5" / "best.pt"
    active_model_path = configured_path if configured_path.exists() else (
        fallback_phase5_path if fallback_phase5_path.exists() else None
    )
    checks["ml_model_present"] = active_model_path is not None
    details["model_checkpoint"] = "verified" if checks["ml_model_present"] else "missing"
    details["active_model_path"] = (
        str(active_model_path.relative_to(base_dir))
        if active_model_path and active_model_path.is_relative_to(base_dir)
        else (str(active_model_path) if active_model_path else configured_rel)
    )
=======
    model_path = Path(current_app.config.get("BASE_DIR", ".")) / "models" / "phase5" / "best.pt"
    checks["ml_model_present"] = model_path.exists()
    details["model_checkpoint"] = "verified" if model_path.exists() else "missing"
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89

    # 4. Asynchronous Task Broker Availability
    try:
        broker_name = queue_manager.get_active_broker_name()
        broker_healthy = True
        if broker_name == "redis" and queue_manager.redis_broker:
            broker_healthy = queue_manager.redis_broker.is_healthy()
        elif queue_manager.threaded_broker:
            broker_healthy = queue_manager.threaded_broker.is_healthy()
        checks["task_queue"] = broker_healthy
        details["task_broker"] = broker_name
    except Exception as exc:
        details["task_queue_error"] = str(exc)

    all_ready = all(checks.values())
    status_code = 200 if all_ready else 503

    return jsonify({
        "status": "ready" if all_ready else "not_ready",
        "ready": all_ready,
        "checks": checks,
        "details": details,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }), status_code


@health_bp.route("/health/metrics", methods=["GET"])
def system_metrics():
    """Operational telemetry endpoint exposing uptime, entity counts, task queue metrics, and system profile."""
    uptime = round(time.time() - _START_TIME, 2)
    counts = {"claims": 0, "users": 0}

    try:
        with get_db_session() as db:
            counts["claims"] = db.query(Claim).count()
            counts["users"] = db.query(User).count()
    except Exception:
        pass

    memory_mb = None
    try:
        import psutil
        process = psutil.Process()
        memory_mb = round(process.memory_info().rss / (1024 * 1024), 2)
    except Exception:
        pass

    # Phase 12 Queue Telemetry
    queue_telemetry = queue_manager.get_queue_metrics()

    return jsonify({
        "status": "ok",
        "uptime_seconds": uptime,
        "entity_counts": counts,
        "queue": queue_telemetry,
        "memory_rss_mb": memory_mb,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }), 200
