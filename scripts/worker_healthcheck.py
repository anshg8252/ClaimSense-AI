#!/usr/bin/env python3
"""Lightweight container healthcheck for the ClaimSense AI background worker.

Verifies without starting an HTTP server or importing heavy ML libraries:
1. A non-zombie worker process running `scripts/run_worker.py` is alive.
2. Redis is reachable via PING when running in Redis broker mode.
"""
import os
import sys
from pathlib import Path
from typing import Tuple


def is_worker_process_alive(proc_root: Path = Path("/proc"), self_pid: int | None = None) -> Tuple[bool, str]:
    """Check /proc for an active, non-zombie `scripts/run_worker.py` process."""
    if self_pid is None:
        self_pid = os.getpid()

    if not proc_root.exists():
        return False, f"procfs unavailable at {proc_root}"

    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == self_pid:
            continue

        try:
            cmdline_raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue

        if not cmdline_raw:
            continue

        args = [arg.decode("utf-8", errors="ignore") for arg in cmdline_raw.split(b"\x00") if arg]
        if not any(arg.endswith("run_worker.py") or "scripts/run_worker.py" in arg for arg in args):
            continue

        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8", errors="ignore")
            # Process state immediately follows the closing ')' of comm field
            rparen = stat_text.rfind(")")
            state = stat_text[rparen + 2 : rparen + 3] if rparen != -1 else ""
            if state == "Z":
                continue
        except OSError:
            continue

        return True, f"worker pid={pid}"

    return False, "no active run_worker.py process found"


def is_redis_reachable(
    redis_url: str,
    timeout_seconds: float = 2.0,
    redis_password: str | None = None,
) -> Tuple[bool, str]:
    """Verify Redis broker responsiveness via PING (with optional password env support)."""
    try:
        import redis
    except ImportError as exc:
        return False, f"redis package unavailable: {exc}"

    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(redis_url)
        pw = redis_password if redis_password is not None else os.getenv("REDIS_PASSWORD", "").strip()
        kwargs = {
            "socket_timeout": timeout_seconds,
            "socket_connect_timeout": timeout_seconds,
        }
        if parsed.password is None and pw:
            kwargs["password"] = pw
        client = redis.Redis.from_url(redis_url, **kwargs)
        ok = bool(client.ping())
        return (True, "redis ping ok") if ok else (False, "redis ping returned false")
    except Exception as exc:
        return False, f"redis ping failed ({type(exc).__name__})"


def check_worker_health(
    proc_root: Path = Path("/proc"),
    self_pid: int | None = None,
    redis_url: str | None = None,
    broker_type: str | None = None,
) -> Tuple[bool, str]:
    """Evaluate overall worker container health."""
    proc_ok, proc_msg = is_worker_process_alive(proc_root=proc_root, self_pid=self_pid)
    if not proc_ok:
        return False, proc_msg

    effective_broker = (broker_type if broker_type is not None else os.getenv("QUEUE_BROKER_TYPE", "redis")).strip().lower()
    if effective_broker in ("redis", "auto"):
        url = (redis_url if redis_url is not None else os.getenv("REDIS_URL", "redis://redis:6379/0")).strip()
        redis_ok, redis_msg = is_redis_reachable(
            url,
            redis_password=os.getenv("REDIS_PASSWORD", "").strip() or None,
        )
        if not redis_ok:
            return False, f"{proc_msg}; {redis_msg}"
        return True, f"{proc_msg}; {redis_msg}"

    return True, proc_msg


def main() -> int:
    healthy, detail = check_worker_health()
    if not healthy:
        print(f"UNHEALTHY: {detail}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
