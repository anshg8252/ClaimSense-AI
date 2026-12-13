"""Phase 5 (EXP-05C): Worker async pipeline latency, container resource profiling, and restart recovery."""
from __future__ import annotations

import csv
import http.cookiejar
import io
import json
import math
import statistics
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw  # type: ignore

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "research" / "configs" / "experiment_suite.json"
RESULTS_DIR = REPO_ROOT / "research" / "results"
LOGS_DIR = REPO_ROOT / "research" / "logs"
REGISTRY_PATH = RESULTS_DIR / "experiment_registry.json"

T_CRITICAL_95 = {
    1: 12.706204736432095,
    2: 4.302652729911275,
    3: 3.182446305284263,
    4: 2.7764451051977987,
    8: 2.3060041350333704,
}


def find_docker_exe() -> str:
    cand = Path(r"C:\Users\grava\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe")
    return str(cand) if cand.exists() else "docker"


def summarize_with_ci(values: List[float]) -> Dict[str, Any]:
    n = len(values)
    mean_v = statistics.mean(values)
    std_v = statistics.stdev(values) if n > 1 else 0.0
    ci95_half = None
    if n > 1 and (n - 1) in T_CRITICAL_95:
        ci95_half = T_CRITICAL_95[n - 1] * (std_v / math.sqrt(n))
    return {
        "n": n,
        "mean": round(mean_v, 4),
        "std": round(std_v, 4),
        "ci95_half_width": round(ci95_half, 4) if ci95_half is not None else None,
        "ci95_low": round(mean_v - ci95_half, 4) if ci95_half is not None else None,
        "ci95_high": round(mean_v + ci95_half, 4) if ci95_half is not None else None,
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def make_opener() -> Tuple[urllib.request.OpenerDirector, http.cookiejar.CookieJar]:
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar),
    )
    return opener, jar


def http_json(
    opener: urllib.request.OpenerDirector,
    method: str,
    url: str,
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 30.0,
) -> Tuple[int, Dict[str, Any]]:
    hdrs = dict(headers or {})
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip().startswith("{") else {"raw": raw}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw}
        return exc.code, data


def build_minimal_pdf(text: str) -> bytes:
    escaped = text.replace("(", "[").replace(")", "]")
    stream = f"BT /F1 11 Tf 40 720 Td ({escaped}) Tj ET".encode("latin-1", errors="replace")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def build_synthetic_damage_jpeg() -> bytes:
    img = Image.new("RGB", (640, 480), (50, 75, 115))
    draw = ImageDraw.Draw(img)
    draw.rectangle([100, 140, 540, 380], fill=(170, 175, 185), outline=(25, 25, 25), width=3)
    draw.line([210, 200, 390, 290], fill=(95, 10, 10), width=6)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def encode_multipart(fields: Dict[str, str], files: Dict[str, Tuple[str, str, bytes]]) -> Tuple[bytes, str]:
    boundary = f"----ClaimSenseWorkerBench{uuid.uuid4().hex}"
    body = bytearray()
    for name, val in fields.items():
        body.extend(f"--{boundary}\r\n".encode("ascii"))
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("ascii"))
        body.extend(val.encode("utf-8"))
        body.extend(b"\r\n")
    for name, (filename, ctype, content) in files.items():
        body.extend(f"--{boundary}\r\n".encode("ascii"))
        body.extend(f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode("ascii"))
        body.extend(f"Content-Type: {ctype}\r\n\r\n".encode("ascii"))
        body.extend(content)
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("ascii"))
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def submit_async_claim(
    opener: urllib.request.OpenerDirector,
    base_url: str,
    csrf_token: str,
    tag: str,
) -> Tuple[int, Dict[str, Any], float]:
    fields = {
        "claimant_name": "Worker Research Claimant",
        "policy_number": f"POL-WRK-{tag}",
        "vehicle_number": "MH12WRK4000",
        "accident_date": "2026-12-01",
        "claim_description": "Front bumper scratch and headlamp damage during automated async pipeline evaluation.",
        "incident_location": "Synthetic Lab",
    }
    pdf_bytes = build_minimal_pdf(f"Policy: {fields['policy_number']} Amount: 18500 INR Vehicle: {fields['vehicle_number']}")
    img_bytes = build_synthetic_damage_jpeg()
    mp_body, mp_ctype = encode_multipart(
        fields,
        {
            "policy_document": ("policy.pdf", "application/pdf", pdf_bytes),
            "claim_form": ("claim_form.pdf", "application/pdf", pdf_bytes),
            "invoice_document": ("invoice.pdf", "application/pdf", pdf_bytes),
            "vehicle_image": ("damage.jpg", "image/jpeg", img_bytes),
        },
    )
    req = urllib.request.Request(
        f"{base_url}/api/claims?async=true",
        data=mp_body,
        headers={"Content-Type": mp_ctype, "X-CSRFToken": csrf_token},
        method="POST",
    )
    t0 = time.perf_counter()
    with opener.open(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return resp.status, data, time.perf_counter() - t0


def collect_resource_telemetry() -> Dict[str, Any]:
    docker_exe = find_docker_exe()
    containers = ["claimsense-redis", "claimsense-app", "claimsense-worker", "claimsense-nginx", "claimsense-backup"]
    telemetry: Dict[str, Any] = {"containers": {}}

    stats_proc = subprocess.run(
        [docker_exe, "stats", "--no-stream", "--format", "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}", *containers],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if stats_proc.returncode == 0:
        for line in stats_proc.stdout.splitlines():
            parts = line.strip().split("|")
            if len(parts) == 4:
                name, cpu_s, mem_u, mem_p = parts
                used_part = mem_u.split("/")[0].strip()
                telemetry["containers"][name] = {
                    "cpu_percent_str": cpu_s,
                    "mem_usage_str": mem_u,
                    "mem_used_parsed": used_part,
                    "mem_percent_str": mem_p,
                }

    for name in containers:
        insp = subprocess.run(
            [docker_exe, "inspect", "--format", "{{.State.Status}}|{{.RestartCount}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", name],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if insp.returncode == 0:
            p = insp.stdout.strip().split("|")
            telemetry["containers"].setdefault(name, {}).update({
                "status": p[0],
                "restart_count": int(p[1]) if p[1].isdigit() else 0,
                "health": p[2] if len(p) > 2 else "none",
            })

    # Query SQLite DB sizes & Redis memory inside running containers
    py_db_probe = (
        "import os; from pathlib import Path; "
        "p=Path('/app/data/claimsense.db'); "
        "wal=Path('/app/data/claimsense.db-wal'); "
        "shm=Path('/app/data/claimsense.db-shm'); "
        "import shutil; du=shutil.disk_usage('/app/data'); "
        "print(f'{p.stat().st_size if p.exists() else 0}|{wal.stat().st_size if wal.exists() else 0}|{shm.stat().st_size if shm.exists() else 0}|{du.free}')"
    )
    db_proc = subprocess.run(
        [docker_exe, "exec", "claimsense-app", "python", "-c", py_db_probe],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if db_proc.returncode == 0 and "|" in db_proc.stdout:
        parts = db_proc.stdout.strip().splitlines()[-1].split("|")
        telemetry["storage"] = {
            "sqlite_db_bytes": int(parts[0]),
            "sqlite_db_mb": round(int(parts[0]) / (1024 * 1024), 4),
            "sqlite_wal_bytes": int(parts[1]),
            "sqlite_shm_bytes": int(parts[2]),
            "container_disk_free_gb": round(int(parts[3]) / (1024 ** 3), 2),
        }

    redis_probe = (
        "import os, redis; "
        "r = redis.from_url(os.environ.get('REDIS_URL', 'redis://redis:6379/0')); "
        "info = r.info('memory'); "
        "print(f\"{info.get('used_memory', 0)}|{info.get('used_memory_rss', 0)}|{info.get('used_memory_peak', 0)}\")"
    )
    red_proc = subprocess.run(
        [docker_exe, "exec", "claimsense-app", "python", "-c", redis_probe],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if red_proc.returncode == 0 and "|" in red_proc.stdout:
        rparts = red_proc.stdout.strip().splitlines()[-1].split("|")
        telemetry["redis_memory"] = {
            "used_memory_bytes": int(rparts[0]),
            "used_memory_mb": round(int(rparts[0]) / (1024 * 1024), 4),
            "used_memory_rss_mb": round(int(rparts[1]) / (1024 * 1024), 4),
            "used_memory_peak_mb": round(int(rparts[2]) / (1024 * 1024), 4),
        }

    return telemetry


def wait_container_healthy(docker_exe: str, service_container: str, timeout_s: float = 90.0) -> Tuple[bool, float]:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout_s:
        proc = subprocess.run(
            [docker_exe, "inspect", "--format", "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", service_container],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip() == "running|healthy":
            return True, round(time.perf_counter() - t0, 3)
        time.sleep(0.5)
    return False, round(time.perf_counter() - t0, 3)


def wait_ready_http(opener: urllib.request.OpenerDirector, base_url: str, timeout_s: float = 60.0) -> Tuple[bool, float]:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout_s:
        st, data = http_json(opener, "GET", f"{base_url}/api/health/ready", timeout=5.0)
        if st == 200 and data.get("status") == "ready":
            return True, round(time.perf_counter() - t0, 3)
        time.sleep(0.5)
    return False, round(time.perf_counter() - t0, 3)


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    full_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    cfg = full_cfg["worker_recovery"]
    base_url = cfg["base_url"].rstrip("/")
    exp_id = cfg["experiment_id"]
    docker_exe = find_docker_exe()
    started_at = datetime.now(timezone.utc).isoformat()
    log_lines: List[str] = [f"[{started_at}] Starting {exp_id}"]

    opener, _ = make_opener()
    suffix = uuid.uuid4().hex[:8]
    username = f"res_wrk_{suffix}"
    password = f"WrkEval!{suffix}9"
    email = f"{username}@example.invalid"

    _, csrf_resp = http_json(opener, "GET", f"{base_url}/api/auth/csrf-token")
    csrf_token = csrf_resp.get("csrf_token", "")
    st_s, resp_s = http_json(
        opener,
        "POST",
        f"{base_url}/api/auth/signup",
        payload={
            "full_name": "Worker Research User",
            "username": username,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
        headers={"X-CSRFToken": csrf_token},
    )
    if st_s not in (200, 201):
        raise RuntimeError(f"Signup failed: {st_s} {resp_s}")
    csrf_token = resp_s.get("csrf_token") or csrf_token

    st_l, resp_l = http_json(
        opener,
        "POST",
        f"{base_url}/api/auth/login",
        payload={"identifier": username, "password": password},
        headers={"X-CSRFToken": csrf_token},
    )
    if st_l != 200:
        raise RuntimeError(f"Login failed: {st_l} {resp_l}")
    csrf_token = resp_l.get("csrf_token") or csrf_token
    log_lines.append(f"Authenticated worker experiment user '{username}'.")

    # Warm-up 1 async claim
    st_w, data_w, _ = submit_async_claim(opener, base_url, csrf_token, f"WARM{suffix[:4]}")
    if st_w != 202:
        raise RuntimeError(f"Warmup async claim failed: {st_w} {data_w}")
    warm_id = data_w["claim_id"]
    for _ in range(180):
        st_p, status_p = http_json(opener, "GET", f"{base_url}/api/claims/{warm_id}/status")
        if st_p == 200 and status_p.get("status") in ("completed", "failed"):
            break
        time.sleep(0.5)
    log_lines.append(f"Warm-up async claim '{warm_id}' finished with status={status_p.get('status')}.")

    # Part 1: 3 repeated runs x 3 sequential async tasks
    task_rows: List[Dict[str, Any]] = []
    run_e2e_means: List[float] = []
    run_wait_means: List[float] = []
    run_exec_means: List[float] = []
    completed_count = 0
    failed_count = 0
    total_retries = 0
    last_completed_claim_id = warm_id

    for run_idx in range(1, int(cfg["repeated_runs"]) + 1):
        batch_e2e: List[float] = []
        batch_wait: List[float] = []
        batch_exec: List[float] = []
        for task_idx in range(1, int(cfg["tasks_per_run"]) + 1):
            t_submit_start = time.perf_counter()
            st_sub, sub_data, submit_http_s = submit_async_claim(
                opener,
                base_url,
                csrf_token,
                f"R{run_idx}T{task_idx}{suffix[:3]}",
            )
            t_accepted = time.perf_counter()
            claim_id = sub_data["claim_id"]
            task_id = sub_data.get("task_id")

            t_started: Optional[float] = None
            t_finished: Optional[float] = None
            final_status = "timeout"
            final_stage = "UNKNOWN"
            retry_cnt = 0
            worker_id = ""

            while time.perf_counter() - t_accepted < float(cfg["task_timeout_seconds"]):
                st_st, st_data = http_json(opener, "GET", f"{base_url}/api/claims/{claim_id}/status")
                if st_st == 200:
                    cur_status = str(st_data.get("status", "")).lower()
                    if cur_status in ("processing", "completed", "failed") and t_started is None:
                        t_started = time.perf_counter()
                    if cur_status in ("completed", "failed"):
                        t_finished = time.perf_counter()
                        final_status = cur_status
                        final_stage = str(st_data.get("stage", ""))
                        retry_cnt = int(st_data.get("retry_count") or 0)
                        worker_id = str(st_data.get("worker_id") or "")
                        break
                time.sleep(float(cfg["poll_interval_seconds"]))

            if t_started is None:
                t_started = t_finished or time.perf_counter()
            if t_finished is None:
                t_finished = time.perf_counter()

            queue_wait_s = max(0.0, t_started - t_accepted)
            exec_s = max(0.0, t_finished - t_started)
            e2e_s = max(0.0, t_finished - t_submit_start)

            if final_status == "completed":
                completed_count += 1
                last_completed_claim_id = claim_id
            else:
                failed_count += 1
            total_retries += retry_cnt

            batch_wait.append(queue_wait_s)
            batch_exec.append(exec_s)
            batch_e2e.append(e2e_s)

            task_rows.append({
                "experiment_id": exp_id,
                "run": run_idx,
                "task_idx": task_idx,
                "claim_id": claim_id,
                "task_id": task_id,
                "submit_http_s": round(submit_http_s, 4),
                "queue_wait_s": round(queue_wait_s, 4),
                "execution_s": round(exec_s, 4),
                "e2e_s": round(e2e_s, 4),
                "final_status": final_status,
                "final_stage": final_stage,
                "retry_count": retry_cnt,
                "worker_id": worker_id,
            })

        run_wait_means.append(statistics.mean(batch_wait))
        run_exec_means.append(statistics.mean(batch_exec))
        run_e2e_means.append(statistics.mean(batch_e2e))
        log_lines.append(
            f"Run {run_idx}: wait_mean={run_wait_means[-1]:.3f}s, exec_mean={run_exec_means[-1]:.3f}s, "
            f"e2e_mean={run_e2e_means[-1]:.3f}s"
        )

    # Verify E2E report PDF & verdict endpoints on last completed claim
    st_v, v_data = http_json(opener, "GET", f"{base_url}/api/claims/{last_completed_claim_id}/verdict")
    req_pdf = urllib.request.Request(f"{base_url}/api/claims/{last_completed_claim_id}/report", method="GET")
    with opener.open(req_pdf, timeout=20) as resp_pdf:
        pdf_hdr = resp_pdf.read(8)
        pdf_status = resp_pdf.status
    e2e_verification = {
        "verified_claim_id": last_completed_claim_id,
        "verdict_http_status": st_v,
        "final_verdict": (v_data.get("verdict") or {}).get("final_verdict"),
        "report_pdf_http_status": pdf_status,
        "report_pdf_magic_valid": pdf_hdr.startswith(b"%PDF"),
    }
    log_lines.append(f"E2E Verdict & PDF report verification: {e2e_verification}")

    # Capture active stack telemetry before restart tests
    steady_telemetry = collect_resource_telemetry()

    # Part 2: Controlled Worker & Redis Restart Recovery Trials (3 trials each)
    recovery_records: List[Dict[str, Any]] = []
    worker_recovery_times: List[float] = []
    redis_recovery_times: List[float] = []

    for trial in range(1, 4):
        # Worker interruption + restart recovery under an active async submission
        _, intr_claim, _ = submit_async_claim(opener, base_url, csrf_token, f"INTW{trial}{suffix[:2]}")
        intr_cid = intr_claim["claim_id"]

        t_cmd0 = time.perf_counter()
        subprocess.run(
            [docker_exe, "compose", "--profile", "backup", "restart", "worker"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=90,
            check=True,
        )
        healthy_ok, health_elapsed = wait_container_healthy(docker_exe, "claimsense-worker", timeout_s=90.0)
        total_restart_s = round(time.perf_counter() - t_cmd0, 3)

        # Observe what happens to interrupted claim within 20s; retry if interrupted mid-flight
        intr_status = "unknown"
        for _ in range(40):
            _, st_intr = http_json(opener, "GET", f"{base_url}/api/claims/{intr_cid}/status")
            intr_status = str(st_intr.get("status", "")).lower()
            if intr_status in ("completed", "failed"):
                break
            time.sleep(0.5)

        manual_retry_needed = False
        if intr_status not in ("completed",):
            manual_retry_needed = True
            http_json(
                opener,
                "POST",
                f"{base_url}/api/claims/{intr_cid}/retry-task",
                payload={},
                headers={"X-CSRFToken": csrf_token},
            )
            for _ in range(60):
                _, st_intr2 = http_json(opener, "GET", f"{base_url}/api/claims/{intr_cid}/status")
                intr_status = str(st_intr2.get("status", "")).lower()
                if intr_status in ("completed", "failed"):
                    break
                time.sleep(0.5)

        worker_recovery_times.append(total_restart_s)
        recovery_records.append({
            "target": "claimsense-worker",
            "trial": trial,
            "restart_plus_healthy_s": total_restart_s,
            "container_healthy": healthy_ok,
            "interrupted_claim_id": intr_cid,
            "post_restart_status": intr_status,
            "manual_retry_triggered": manual_retry_needed,
        })
        log_lines.append(
            f"Worker restart trial {trial}: healthy={healthy_ok} in {total_restart_s}s, "
            f"interrupted_claim={intr_cid} status={intr_status} manual_retry={manual_retry_needed}"
        )

    for trial in range(1, 4):
        t_cmd0 = time.perf_counter()
        subprocess.run(
            [docker_exe, "compose", "--profile", "backup", "restart", "redis"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=90,
            check=True,
        )
        redis_ok, _ = wait_container_healthy(docker_exe, "claimsense-redis", timeout_s=60.0)
        ready_ok, _ = wait_ready_http(opener, base_url, timeout_s=60.0)
        total_redis_s = round(time.perf_counter() - t_cmd0, 3)
        redis_recovery_times.append(total_redis_s)
        recovery_records.append({
            "target": "claimsense-redis",
            "trial": trial,
            "restart_plus_healthy_s": total_redis_s,
            "container_healthy": redis_ok,
            "api_ready_after_restart": ready_ok,
        })
        log_lines.append(
            f"Redis restart trial {trial}: healthy={redis_ok}, api_ready={ready_ok} in {total_redis_s}s"
        )

    post_recovery_telemetry = collect_resource_telemetry()
    finished_at = datetime.now(timezone.utc).isoformat()
    log_lines.append(f"[{finished_at}] Finished {exp_id}")

    raw_csv_path = RESULTS_DIR / "exp_05c_worker_tasks_raw.csv"
    with raw_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "experiment_id",
                "run",
                "task_idx",
                "claim_id",
                "task_id",
                "submit_http_s",
                "queue_wait_s",
                "execution_s",
                "e2e_s",
                "final_status",
                "final_stage",
                "retry_count",
                "worker_id",
            ],
        )
        writer.writeheader()
        writer.writerows(task_rows)

    all_waits = [r["queue_wait_s"] for r in task_rows]
    all_execs = [r["execution_s"] for r in task_rows]
    all_e2es = [r["e2e_s"] for r in task_rows]

    summary_obj = {
        "experiment_id": exp_id,
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "synthetic_user": username,
        "warmup_claim_id": warm_id,
        "config": cfg,
        "task_counts": {
            "total_measured_tasks": len(task_rows),
            "completed": completed_count,
            "failed": failed_count,
            "total_retries": total_retries,
        },
        "pooled_task_timings_s": {
            "queue_wait_s": summarize_with_ci(all_waits),
            "execution_s": summarize_with_ci(all_execs),
            "e2e_s": summarize_with_ci(all_e2es),
        },
        "run_level_timings_s": {
            "queue_wait_s": summarize_with_ci(run_wait_means),
            "execution_s": summarize_with_ci(run_exec_means),
            "e2e_s": summarize_with_ci(run_e2e_means),
        },
        "e2e_verdict_and_pdf_check": e2e_verification,
        "restart_recovery_trials": recovery_records,
        "restart_recovery_summary_s": {
            "worker_restart": summarize_with_ci(worker_recovery_times),
            "redis_restart": summarize_with_ci(redis_recovery_times),
        },
        "resource_telemetry_steady": steady_telemetry,
        "resource_telemetry_post_recovery": post_recovery_telemetry,
    }

    json_path = RESULTS_DIR / "exp_05c_worker_recovery.json"
    json_path.write_text(json.dumps(summary_obj, indent=2), encoding="utf-8")
    (LOGS_DIR / "exp_05c_worker_recovery.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8")) if REGISTRY_PATH.exists() else {"experiments": {}}
    reg.setdefault("experiments", {})[exp_id] = {
        "experiment_id": exp_id,
        "type": "worker_queue_recovery_and_resource_telemetry",
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "status": "COMPLETED",
        "outputs": [
            "research/results/exp_05c_worker_recovery.json",
            "research/results/exp_05c_worker_tasks_raw.csv",
            "research/logs/exp_05c_worker_recovery.log",
        ],
    }
    REGISTRY_PATH.write_text(json.dumps(reg, indent=2), encoding="utf-8")
    print(f"Saved {json_path}")


if __name__ == "__main__":
    main()
