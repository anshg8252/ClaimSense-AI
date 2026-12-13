"""Health, readiness, liveness, and telemetry routes for ClaimSense AI (Production Hardened)."""
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, current_app, jsonify
from sqlalchemy import text

from backend.database.db import (
    get_engine,
    get_db_session,
    is_database_initialized,
    verify_database_schema,
)
from backend.database.models import Claim, User
from backend.services.queue.manager import queue_manager
from backend.utils.auth import resolve_active_session_user
from backend.utils.logger import setup_logger

logger = setup_logger("claimsense.health")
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

    # 1. Database Connectivity, Schema Initialization & Journal Mode
    try:
        if not is_database_initialized():
            raise RuntimeError("Database initialization has not completed.")
        engine = get_engine()
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1")).scalar()
            if result != 1:
                raise RuntimeError("Database connectivity check returned unexpected scalar.")

            # Query journal mode for SQLite
            if str(engine.url).startswith("sqlite"):
                mode = conn.execute(text("PRAGMA journal_mode")).scalar()
                details["sqlite_journal_mode"] = str(mode).upper()
        verify_database_schema(engine)
        checks["database"] = True
    except Exception as exc:
        logger.warning(f"Readiness database check failed: {exc}")
        details["database_status"] = "unavailable"

    # 2. Upload Storage Accessibility
    try:
        upload_folder = Path(current_app.config.get("UPLOAD_FOLDER", "uploads"))
        upload_folder.mkdir(parents=True, exist_ok=True)
        test_file = upload_folder / ".probe_check"
        test_file.write_text("ok", encoding="utf-8")
        test_file.unlink(missing_ok=True)
        checks["storage_uploads"] = True
    except Exception as exc:
        logger.warning(f"Readiness storage check failed: {exc}")
        details["storage_status"] = "unavailable"

    # 3. Model Weight Checkpoint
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

    # 4. Asynchronous Task Broker Availability
    try:
        broker_name = queue_manager.get_active_broker_name()
        if broker_name == "redis":
            broker_healthy = bool(queue_manager.redis_broker and queue_manager.redis_broker.is_healthy())
        elif queue_manager.threaded_broker:
            broker_healthy = queue_manager.threaded_broker.is_healthy()
        else:
            broker_healthy = False
        checks["task_queue"] = broker_healthy
        details["task_broker"] = broker_name
    except Exception as exc:
        logger.warning(f"Readiness task queue check failed: {exc}")
        details["task_queue_status"] = "unavailable"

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
    """Restricted operational telemetry endpoint requiring an active assessor or admin session."""
    with get_db_session() as db:
        active_user = resolve_active_session_user(db)
        if not active_user:
            return jsonify({
                "success": False,
                "error": "Unauthorized",
                "message": "Authentication required to access operational metrics.",
            }), 401
        if active_user.role not in ("assessor", "admin"):
            return jsonify({
                "success": False,
                "error": "Forbidden",
                "message": "Assessor or administrator privileges are required to view system metrics.",
            }), 403

        counts = {
            "claims": db.query(Claim).count(),
            "users": db.query(User).count(),
        }

    uptime = round(time.time() - _START_TIME, 2)
    cpu_percent = None
    memory_mb = None
    system_memory_percent = None
    try:
        import psutil
        process = psutil.Process()
        memory_mb = round(process.memory_info().rss / (1024 * 1024), 2)
        cpu_percent = round(psutil.cpu_percent(interval=None), 2)
        system_memory_percent = round(psutil.virtual_memory().percent, 2)
    except Exception:
        pass

    from backend.services.monitoring import (
        evaluate_health_alerts,
        get_backup_metrics,
        get_database_storage_metrics,
        get_disk_metrics,
        get_latency_stats,
        get_redis_metrics,
    )

    # Phase 12 Queue Telemetry
    queue_telemetry = queue_manager.get_queue_metrics()
    db_path = Path(current_app.config.get("DATABASE_PATH", "data/claimsense.db"))
    upload_path = Path(current_app.config.get("UPLOAD_FOLDER", "uploads"))
    backup_path = Path(current_app.config.get("BACKUP_FOLDER", "backups"))

    try:
        engine = get_engine()
    except Exception:
        engine = None

    db_metrics = get_database_storage_metrics(db_path, engine=engine)
    disk_metrics = get_disk_metrics(upload_path)
    redis_metrics = get_redis_metrics(queue_manager.redis_broker)
    backup_metrics = get_backup_metrics(backup_path)
    latency_metrics = get_latency_stats()
    alerts = evaluate_health_alerts(
        queue_metrics=queue_telemetry,
        redis_metrics=redis_metrics,
        disk_metrics=disk_metrics,
        db_metrics=db_metrics,
        backup_metrics=backup_metrics,
        latency_metrics=latency_metrics,
    )

    return jsonify({
        "status": "ok",
        "uptime_seconds": uptime,
        "entity_counts": counts,
        "queue": queue_telemetry,
        "cpu_percent": cpu_percent,
        "memory_rss_mb": memory_mb,
        "system_memory_percent": system_memory_percent,
        "database": db_metrics,
        "disk": disk_metrics,
        "redis": redis_metrics,
        "backups": backup_metrics,
        "latency": latency_metrics,
        "alerts": alerts,
        "python_version": platform_python_version(),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }), 200


def platform_python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
