"""Host-side lightweight monitoring collector for ClaimSense AI Docker Compose stack.

Collects container status, healthchecks, RestartCount, CPU/RAM usage (`docker stats`),
HTTP endpoint availability/latency (`http://127.0.0.1`), and optionally authenticated
`/api/health/metrics` or direct container telemetry without mounting Docker socket
into application containers.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_CONTAINERS = (
    "claimsense-redis",
    "claimsense-app",
    "claimsense-worker",
    "claimsense-nginx",
    "claimsense-backup",
)


def _find_docker_bin() -> str:
    found = shutil.which("docker")
    if found:
        return found
    win_candidate = Path(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe")
    local_candidate = Path(r"C:\Users\grava\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe")
    for cand in (local_candidate, win_candidate):
        if cand.exists():
            return str(cand)
    return "docker"


def inspect_containers(
    container_names: tuple[str, ...] = DEFAULT_CONTAINERS,
    *,
    docker_bin: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """Inspect Docker container running state, health status, and RestartCount."""
    exe = docker_bin or _find_docker_bin()
    results: Dict[str, Dict[str, Any]] = {}

    for name in container_names:
        proc = subprocess.run(
            [
                exe,
                "inspect",
                "--format",
                "{{.State.Status}}|{{.RestartCount}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
                name,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            results[name] = {"present": False, "status": "missing", "restart_count": 0, "health": "missing"}
            continue
        parts = proc.stdout.strip().split("|")
        status = parts[0] if len(parts) > 0 else "unknown"
        restarts = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        health = parts[2] if len(parts) > 2 else "none"
        results[name] = {
            "present": True,
            "status": status,
            "restart_count": restarts,
            "health": health,
        }

    # Attach live CPU/RAM snapshot from docker stats --no-stream
    stats_proc = subprocess.run(
        [
            exe,
            "stats",
            "--no-stream",
            "--format",
            "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}",
            *[name for name, info in results.items() if info.get("status") == "running"],
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if stats_proc.returncode == 0:
        for line in stats_proc.stdout.splitlines():
            parts = line.strip().split("|")
            if len(parts) == 4 and parts[0] in results:
                results[parts[0]]["cpu_percent"] = parts[1]
                results[parts[0]]["memory_usage"] = parts[2]
                results[parts[0]]["memory_percent"] = parts[3]

    return results


def probe_http_endpoints(base_url: str = "http://127.0.0.1") -> Dict[str, Any]:
    """Probe public health/liveness/readiness HTTP endpoints bypassing system HTTP proxies."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    endpoints = ("/api/health", "/api/health/live", "/api/health/ready")
    out: Dict[str, Any] = {}
    for path in endpoints:
        t0 = time.perf_counter()
        try:
            with opener.open(base_url.rstrip("/") + path, timeout=5) as resp:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                payload = json.loads(resp.read().decode("utf-8"))
                out[path] = {"status_code": resp.status, "latency_ms": elapsed_ms, "body": payload}
        except urllib.error.HTTPError as err:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            try:
                payload = json.loads(err.read().decode("utf-8"))
            except Exception:
                payload = {}
            out[path] = {"status_code": err.code, "latency_ms": elapsed_ms, "body": payload}
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            out[path] = {"status_code": 0, "latency_ms": elapsed_ms, "error": type(exc).__name__}
    return out


def collect_container_runtime_telemetry(repo_root: Path, docker_bin: Optional[str] = None) -> Dict[str, Any]:
    """Collect DB size, queue counts, backup age, and Redis memory via Compose containers."""
    exe = docker_bin or _find_docker_bin()
    telemetry: Dict[str, Any] = {}

    app_py = (
        "import json, os, shutil, sqlite3, time; "
        "from pathlib import Path; "
        "db_p = Path('/app/data/claimsense.db'); "
        "wal_p = Path('/app/data/claimsense.db-wal'); "
        "conn = sqlite3.connect('file:/app/data/claimsense.db?mode=ro', uri=True); "
        "counts = {k: conn.execute(f\"SELECT COUNT(*) FROM processing_tasks WHERE status='{k}'\").fetchone()[0] "
        "for k in ('QUEUED','PROCESSING','COMPLETED','FAILED')}; "
        "claims = conn.execute('SELECT COUNT(*) FROM claims').fetchone()[0]; "
        "users = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]; "
        "conn.close(); "
        "du = shutil.disk_usage('/app/uploads'); "
        "bks = [p for p in Path('/app/backups').glob('claimsense_*.db*') if p.is_file() and not p.name.endswith('.sha256')]; "
        "newest = max(bks, key=lambda p: p.stat().st_mtime) if bks else None; "
        "print(json.dumps({'db_bytes': db_p.stat().st_size if db_p.exists() else 0, "
        "'wal_bytes': wal_p.stat().st_size if wal_p.exists() else 0, "
        "'claims': claims, 'users': users, 'task_counts': counts, "
        "'disk_used_pct': round((du.used/du.total)*100, 2), 'disk_free_gb': round(du.free/(1024**3), 2), "
        "'backup_count': len(bks), 'backup_age_hours': round((time.time()-newest.stat().st_mtime)/3600, 2) if newest else None}))"
    )
    app_proc = subprocess.run(
        [exe, "compose", "--profile", "backup", "exec", "-T", "app", "python", "-c", app_py],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if app_proc.returncode == 0 and app_proc.stdout.strip():
        try:
            telemetry["storage_and_db"] = json.loads(app_proc.stdout.strip().splitlines()[-1])
        except Exception:
            pass

    redis_proc = subprocess.run(
        [
            exe,
            "compose",
            "exec",
            "-T",
            "redis",
            "sh",
            "-c",
            "REDISCLI_AUTH=\"$REDIS_PASSWORD\" redis-cli --no-auth-warning LLEN claimsense:tasks:claims && "
            "REDISCLI_AUTH=\"$REDIS_PASSWORD\" redis-cli --no-auth-warning INFO memory | grep -E 'used_memory:|used_memory_peak:'",
        ],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if redis_proc.returncode == 0:
        lines = [ln.strip() for ln in redis_proc.stdout.splitlines() if ln.strip()]
        r_info: Dict[str, Any] = {}
        if lines and lines[0].isdigit():
            r_info["queue_depth"] = int(lines[0])
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                if v.isdigit():
                    r_info[f"{k}_mb"] = round(int(v) / (1024 * 1024), 2)
        telemetry["redis"] = r_info

    return telemetry


def evaluate_host_alerts(snapshot: Dict[str, Any]) -> List[Dict[str, str]]:
    """Evaluate actionable health alerts from host container, HTTP, storage, and Redis checks."""
    alerts: List[Dict[str, str]] = []
    containers = snapshot.get("containers", {})
    for name, info in containers.items():
        if not info.get("present") or info.get("status") != "running":
            alerts.append({
                "severity": "CRITICAL",
                "code": "CONTAINER_DOWN",
                "message": f"Container {name} is not running (status={info.get('status')}).",
            })
        elif info.get("health") not in ("healthy", "none"):
            alerts.append({
                "severity": "CRITICAL",
                "code": "CONTAINER_UNHEALTHY",
                "message": f"Container {name} health status is {info.get('health')}.",
            })
        if int(info.get("restart_count") or 0) > 0:
            alerts.append({
                "severity": "WARNING",
                "code": "CONTAINER_RESTARTS_DETECTED",
                "message": f"Container {name} has restarted {info.get('restart_count')} time(s).",
            })

    http_probes = snapshot.get("http", {})
    ready = http_probes.get("/api/health/ready", {})
    if ready.get("status_code") != 200:
        alerts.append({
            "severity": "CRITICAL",
            "code": "READINESS_FAILED",
            "message": f"Readiness probe returned HTTP {ready.get('status_code')}.",
        })

    sdb = (snapshot.get("runtime") or {}).get("storage_and_db", {})
    if sdb:
        used_pct = float(sdb.get("disk_used_pct") or 0.0)
        if used_pct >= 90.0:
            alerts.append({
                "severity": "CRITICAL",
                "code": "DISK_SPACE_CRITICAL",
                "message": f"Container volume partition usage critical ({used_pct:.1f}%).",
            })
        elif used_pct >= 80.0:
            alerts.append({
                "severity": "WARNING",
                "code": "DISK_SPACE_HIGH",
                "message": f"Container volume partition usage elevated ({used_pct:.1f}%).",
            })
        failed_tasks = int((sdb.get("task_counts") or {}).get("FAILED", 0))
        if failed_tasks > 0:
            alerts.append({
                "severity": "WARNING",
                "code": "FAILED_TASKS_PRESENT",
                "message": f"{failed_tasks} failed processing task(s) recorded in SQLite.",
            })
        b_age = sdb.get("backup_age_hours")
        if b_age is None or float(b_age) > 36.0:
            alerts.append({
                "severity": "WARNING",
                "code": "BACKUP_STALE_OR_MISSING",
                "message": f"Encrypted backup age check warning (age_hours={b_age}).",
            })

    q_depth = int(((snapshot.get("runtime") or {}).get("redis") or {}).get("queue_depth") or 0)
    if q_depth >= 50:
        alerts.append({
            "severity": "CRITICAL",
            "code": "QUEUE_BACKLOG_CRITICAL",
            "message": f"Redis queue depth is critical ({q_depth} items).",
        })
    elif q_depth >= 10:
        alerts.append({
            "severity": "WARNING",
            "code": "QUEUE_BACKLOG_HIGH",
            "message": f"Redis queue depth is elevated ({q_depth} items).",
        })

    return alerts


def collect_full_snapshot(
    *,
    repo_root: Path,
    base_url: str = "http://127.0.0.1",
    docker_bin: Optional[str] = None,
) -> Dict[str, Any]:
    containers = inspect_containers(docker_bin=docker_bin)
    http_probes = probe_http_endpoints(base_url=base_url)
    runtime = collect_container_runtime_telemetry(repo_root=repo_root, docker_bin=docker_bin)
    snapshot = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "containers": containers,
        "http": http_probes,
        "runtime": runtime,
    }
    snapshot["alerts"] = evaluate_host_alerts(snapshot)
    return snapshot


def main() -> int:
    parser = argparse.ArgumentParser(description="ClaimSense AI Host Stack Monitor")
    parser.add_argument("--base-url", default="http://127.0.0.1", help="Nginx loopback base URL")
    parser.add_argument("--json", action="store_true", help="Print JSON telemetry snapshot")
    parser.add_argument("--snapshot", type=str, default=None, help="Write JSON snapshot to path")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any WARNING/CRITICAL alerts exist")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    snapshot = collect_full_snapshot(repo_root=repo_root, base_url=args.base_url)

    if args.snapshot:
        out_p = Path(args.snapshot)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(snapshot, indent=2))
    else:
        print("=" * 72)
        print(f"ClaimSense AI Stack Monitor @ {snapshot['timestamp']}")
        print("=" * 72)
        for name, info in snapshot["containers"].items():
            print(
                f"  {name:18s} status={info.get('status')} health={info.get('health')} "
                f"restarts={info.get('restart_count')} cpu={info.get('cpu_percent', '-')} mem={info.get('memory_usage', '-')}"
            )
        for ep, info in snapshot["http"].items():
            print(f"  HTTP {ep:20s} code={info.get('status_code')} latency={info.get('latency_ms')}ms")
        sdb = (snapshot.get("runtime") or {}).get("storage_and_db", {})
        if sdb:
            print(
                f"  SQLite db={sdb.get('db_bytes')}B wal={sdb.get('wal_bytes')}B "
                f"disk_used={sdb.get('disk_used_pct')}% backups={sdb.get('backup_count')} "
                f"tasks={sdb.get('task_counts')}"
            )
        redis_rt = (snapshot.get("runtime") or {}).get("redis", {})
        if redis_rt:
            print(f"  Redis queue_depth={redis_rt.get('queue_depth')} used_mb={redis_rt.get('used_memory_mb')}")
        print(f"  Alerts: {len(snapshot['alerts'])}")
        for a in snapshot["alerts"]:
            print(f"    [{a['severity']}] {a['code']}: {a['message']}")

    if args.strict and snapshot["alerts"]:
        return 1
    has_crit = any(a["severity"] == "CRITICAL" for a in snapshot["alerts"])
    return 1 if has_crit else 0


if __name__ == "__main__":
    sys.exit(main())
