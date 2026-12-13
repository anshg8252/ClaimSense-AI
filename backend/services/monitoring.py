"""Lightweight local monitoring, latency telemetry, and health alerting for ClaimSense AI."""
import collections
import os
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_MAX_LATENCY_SAMPLES = 500
_lock = threading.RLock()
_latency_samples: collections.deque[float] = collections.deque(maxlen=_MAX_LATENCY_SAMPLES)
_total_requests: int = 0
_error_4xx_count: int = 0
_error_5xx_count: int = 0
_recent_5xx_timestamps: collections.deque[float] = collections.deque(maxlen=100)


def reset_telemetry() -> None:
    """Reset in-memory API latency and error counters (for isolated unit tests)."""
    global _total_requests, _error_4xx_count, _error_5xx_count
    with _lock:
        _latency_samples.clear()
        _recent_5xx_timestamps.clear()
        _total_requests = 0
        _error_4xx_count = 0
        _error_5xx_count = 0


def record_api_request(status_code: int, duration_ms: float) -> None:
    """Record sanitized API latency and status code without storing request paths, queries, or PII."""
    global _total_requests, _error_4xx_count, _error_5xx_count
    safe_ms = max(0.0, float(duration_ms))
    now = time.time()
    with _lock:
        _total_requests += 1
        _latency_samples.append(safe_ms)
        if 400 <= status_code < 500:
            _error_4xx_count += 1
        elif status_code >= 500:
            _error_5xx_count += 1
            _recent_5xx_timestamps.append(now)


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return round(sorted_vals[0], 2)
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = rank - lo
    val = sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac
    return round(val, 2)


def get_latency_stats() -> Dict[str, Any]:
    """Return rolling API latency percentiles and status counters."""
    with _lock:
        samples = sorted(_latency_samples)
        cutoff_5m = time.time() - 300.0
        recent_5xx_5m = sum(1 for ts in _recent_5xx_timestamps if ts >= cutoff_5m)
        avg_ms = round(sum(samples) / len(samples), 2) if samples else 0.0
        return {
            "window_samples": len(samples),
            "total_requests": _total_requests,
            "error_4xx": _error_4xx_count,
            "error_5xx": _error_5xx_count,
            "recent_5xx_5m": recent_5xx_5m,
            "avg_ms": avg_ms,
            "p50_ms": _percentile(samples, 50.0),
            "p95_ms": _percentile(samples, 95.0),
            "p99_ms": _percentile(samples, 99.0),
            "max_ms": round(samples[-1], 2) if samples else 0.0,
        }


def get_database_storage_metrics(db_path: Path, engine=None) -> Dict[str, Any]:
    """Measure SQLite main DB and WAL file sizes cleanly."""
    main_bytes = db_path.stat().st_size if db_path.exists() else 0
    wal_path = Path(f"{db_path}-wal")
    wal_bytes = wal_path.stat().st_size if wal_path.exists() else 0
    shm_path = Path(f"{db_path}-shm")
    shm_bytes = shm_path.stat().st_size if shm_path.exists() else 0
    journal_mode = "UNKNOWN"
    if engine is not None and str(engine.url).startswith("sqlite"):
        try:
            from sqlalchemy import text

            with engine.connect() as conn:
                mode = conn.execute(text("PRAGMA journal_mode")).scalar()
                journal_mode = str(mode).upper()
        except Exception:
            pass
    return {
        "size_bytes": main_bytes,
        "size_mb": round(main_bytes / (1024 * 1024), 3),
        "wal_size_bytes": wal_bytes,
        "wal_size_mb": round(wal_bytes / (1024 * 1024), 3),
        "shm_size_bytes": shm_bytes,
        "total_mb": round((main_bytes + wal_bytes + shm_bytes) / (1024 * 1024), 3),
        "journal_mode": journal_mode,
    }


def get_disk_metrics(target_path: Path) -> Dict[str, Any]:
    """Return disk capacity and free percentage for the partition hosting runtime storage."""
    probe = target_path if target_path.exists() else target_path.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    used_pct = round((usage.used / usage.total) * 100.0, 2) if usage.total else 0.0
    gb = 1024 ** 3
    return {
        "total_gb": round(usage.total / gb, 2),
        "used_gb": round(usage.used / gb, 2),
        "free_gb": round(usage.free / gb, 2),
        "used_percent": used_pct,
    }


def get_redis_metrics(redis_broker) -> Dict[str, Any]:
    """Collect Redis memory and client telemetry via existing authenticated broker handle."""
    if not redis_broker:
        return {"configured": False, "healthy": False}
    healthy = bool(redis_broker.is_healthy())
    info_data: Dict[str, Any] = {"configured": True, "healthy": healthy}
    if healthy and getattr(redis_broker, "_client", None) is not None:
        try:
            mem_info = redis_broker._client.info("memory")
            srv_info = redis_broker._client.info("clients")
            used_bytes = int(mem_info.get("used_memory", 0))
            peak_bytes = int(mem_info.get("used_memory_peak", 0))
            info_data["used_memory_mb"] = round(used_bytes / (1024 * 1024), 2)
            info_data["used_memory_peak_mb"] = round(peak_bytes / (1024 * 1024), 2)
            info_data["connected_clients"] = int(srv_info.get("connected_clients", 0))
        except Exception:
            pass
    return info_data


def get_backup_metrics(backup_dir: Path) -> Dict[str, Any]:
    """Inspect backup archive count and age without reading contents."""
    if not backup_dir.exists():
        return {"count": 0, "encrypted_count": 0, "latest_age_hours": None, "latest_size_kb": None}
    archives = [
        p for p in backup_dir.glob("claimsense_*.db*")
        if p.is_file() and not p.name.endswith(".sha256")
    ]
    if not archives:
        return {"count": 0, "encrypted_count": 0, "latest_age_hours": None, "latest_size_kb": None}
    newest = max(archives, key=lambda p: p.stat().st_mtime)
    st = newest.stat()
    age_hours = round(max(0.0, (time.time() - st.st_mtime) / 3600.0), 2)
    return {
        "count": len(archives),
        "encrypted_count": sum(1 for p in archives if p.name.endswith(".enc")),
        "latest_age_hours": age_hours,
        "latest_size_kb": round(st.st_size / 1024.0, 2),
    }


def evaluate_health_alerts(
    *,
    queue_metrics: Dict[str, Any],
    redis_metrics: Dict[str, Any],
    disk_metrics: Dict[str, Any],
    db_metrics: Dict[str, Any],
    backup_metrics: Dict[str, Any],
    latency_metrics: Dict[str, Any],
    queue_warn_depth: int = 10,
    queue_crit_depth: int = 50,
    disk_warn_pct: float = 80.0,
    disk_crit_pct: float = 90.0,
    backup_max_age_hours: float = 36.0,
) -> List[Dict[str, str]]:
    """Compute actionable operational health warnings from current telemetry."""
    alerts: List[Dict[str, str]] = []

    if queue_metrics.get("active_broker") == "redis" and not queue_metrics.get("broker_healthy"):
        alerts.append({
            "severity": "CRITICAL",
            "code": "REDIS_UNAVAILABLE",
            "message": "Strict Redis broker is unhealthy or unreachable.",
        })

    q_depth = int(queue_metrics.get("queue_depth") or 0)
    if q_depth >= queue_crit_depth:
        alerts.append({
            "severity": "CRITICAL",
            "code": "QUEUE_BACKLOG_CRITICAL",
            "message": f"Task queue backlog critical ({q_depth} pending jobs).",
        })
    elif q_depth >= queue_warn_depth:
        alerts.append({
            "severity": "WARNING",
            "code": "QUEUE_BACKLOG_HIGH",
            "message": f"Task queue backlog elevated ({q_depth} pending jobs).",
        })

    failed_count = int((queue_metrics.get("task_counts") or {}).get("failed", 0))
    if failed_count > 0:
        alerts.append({
            "severity": "WARNING",
            "code": "FAILED_TASKS_PRESENT",
            "message": f"{failed_count} processing task(s) are in FAILED state.",
        })

    used_pct = float(disk_metrics.get("used_percent") or 0.0)
    if used_pct >= disk_crit_pct:
        alerts.append({
            "severity": "CRITICAL",
            "code": "DISK_SPACE_CRITICAL",
            "message": f"Storage disk usage critical ({used_pct:.1f}% used).",
        })
    elif used_pct >= disk_warn_pct:
        alerts.append({
            "severity": "WARNING",
            "code": "DISK_SPACE_HIGH",
            "message": f"Storage disk usage elevated ({used_pct:.1f}% used).",
        })

    wal_mb = float(db_metrics.get("wal_size_mb") or 0.0)
    if wal_mb >= 64.0:
        alerts.append({
            "severity": "WARNING",
            "code": "SQLITE_WAL_LARGE",
            "message": f"SQLite WAL file is large ({wal_mb:.1f} MB); checkpoint recommended.",
        })

    latest_age = backup_metrics.get("latest_age_hours")
    if backup_metrics.get("count", 0) == 0:
        alerts.append({
            "severity": "WARNING",
            "code": "NO_BACKUPS_FOUND",
            "message": "No local database backups found in backup directory.",
        })
    elif latest_age is not None and float(latest_age) > backup_max_age_hours:
        alerts.append({
            "severity": "WARNING",
            "code": "BACKUP_STALE",
            "message": f"Latest database backup is {latest_age}h old (threshold {backup_max_age_hours}h).",
        })

    if int(latency_metrics.get("recent_5xx_5m") or 0) > 0:
        alerts.append({
            "severity": "WARNING",
            "code": "RECENT_API_5XX",
            "message": f"{latency_metrics['recent_5xx_5m']} HTTP 5xx error(s) observed in the last 5 minutes.",
        })

    if float(latency_metrics.get("p95_ms") or 0.0) >= 2000.0:
        alerts.append({
            "severity": "WARNING",
            "code": "HIGH_API_LATENCY",
            "message": f"API p95 latency elevated ({latency_metrics['p95_ms']} ms).",
        })

    return alerts
