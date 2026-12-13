"""Phase 5 (EXP-05B): Controlled API latency, throughput, and concurrency benchmark against live Docker stack."""
from __future__ import annotations

import concurrent.futures
import csv
import http.cookiejar
import io
import json
import math
import os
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
}


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    k = (len(ordered) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return ordered[int(k)]
    return ordered[f] * (c - k) + ordered[c] * (k - f)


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
    }


def make_opener(cookie_jar: Optional[http.cookiejar.CookieJar] = None) -> Tuple[urllib.request.OpenerDirector, http.cookiejar.CookieJar]:
    jar = cookie_jar if cookie_jar is not None else http.cookiejar.CookieJar()
    # Explicitly bypass system/corporate HTTP proxies for local 127.0.0.1 benchmarking
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar),
    )
    return opener, jar


def clone_jar(source_jar: http.cookiejar.CookieJar) -> http.cookiejar.CookieJar:
    new_jar = http.cookiejar.CookieJar()
    for c in source_jar:
        new_jar.set_cookie(c)
    return new_jar


def http_json(
    opener: urllib.request.OpenerDirector,
    method: str,
    url: str,
    payload: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 30.0,
) -> Tuple[int, Dict[str, Any], float]:
    hdrs = dict(headers or {})
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    t0 = time.perf_counter()
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return resp.status, json.loads(raw) if raw.strip().startswith("{") else {"raw": raw}, elapsed_ms
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        try:
            data = json.loads(raw)
        except Exception:
            data = {"raw": raw}
        return exc.code, data, elapsed_ms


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
    img = Image.new("RGB", (640, 480), (42, 72, 118))
    draw = ImageDraw.Draw(img)
    draw.rectangle([90, 140, 550, 390], fill=(165, 175, 185), outline=(25, 25, 25), width=3)
    draw.ellipse([150, 310, 240, 400], fill=(30, 30, 30))
    draw.ellipse([410, 310, 500, 400], fill=(30, 30, 30))
    draw.line([230, 210, 360, 275], fill=(80, 15, 15), width=5)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def encode_multipart(fields: Dict[str, str], files: Dict[str, Tuple[str, str, bytes]]) -> Tuple[bytes, str]:
    boundary = f"----ClaimSenseBench{uuid.uuid4().hex}"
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


def capture_docker_snapshot() -> Dict[str, Any]:
    docker_exe = r"C:\Users\grava\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe"
    if not Path(docker_exe).exists():
        docker_exe = "docker"
    containers = ["claimsense-redis", "claimsense-app", "claimsense-worker", "claimsense-nginx", "claimsense-backup"]
    stats: Dict[str, Any] = {}
    proc = subprocess.run(
        [docker_exe, "stats", "--no-stream", "--format", "{{.Name}}|{{.CPUPerc}}|{{.MemUsage}}|{{.MemPerc}}", *containers],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            parts = line.strip().split("|")
            if len(parts) == 4:
                stats[parts[0]] = {
                    "cpu_percent": parts[1],
                    "mem_usage": parts[2],
                    "mem_percent": parts[3],
                }
    return stats


def run_concurrent_requests(
    *,
    workload_name: str,
    method: str,
    url: str,
    concurrency: int,
    total_requests: int,
    base_jar: Optional[http.cookiejar.CookieJar],
    csrf_token: Optional[str],
    payload: Optional[Dict[str, Any]],
    timeout: float,
) -> Tuple[List[Dict[str, Any]], float]:
    def worker_call(req_idx: int) -> Dict[str, Any]:
        jar = clone_jar(base_jar) if base_jar is not None else None
        opener, _ = make_opener(jar)
        hdrs: Dict[str, str] = {}
        if csrf_token and method in ("POST", "PUT", "PATCH", "DELETE"):
            hdrs["X-CSRFToken"] = csrf_token
        t0 = time.perf_counter()
        timed_out = False
        try:
            code, _, _ = http_json(opener, method, url, payload=payload, headers=hdrs, timeout=timeout)
        except Exception:
            code = 0
            timed_out = True
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "idx": req_idx,
            "status_code": code,
            "latency_ms": round(elapsed_ms, 4),
            "success": 200 <= code < 300,
            "timed_out": timed_out,
        }

    t_wall0 = time.perf_counter()
    results: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(worker_call, i) for i in range(total_requests)]
        for fut in concurrent.futures.as_completed(futures):
            results.append(fut.result())
    wall_s = time.perf_counter() - t_wall0
    return results, wall_s


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    full_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    cfg = full_cfg["api_perf"]
    base_url = cfg["base_url"].rstrip("/")
    exp_id = cfg["experiment_id"]
    started_at = datetime.now(timezone.utc).isoformat()

    log_lines: List[str] = [f"[{started_at}] Starting {exp_id} against {base_url}"]
    opener, jar = make_opener()

    # 1. Authenticate one isolated synthetic research user
    suffix = uuid.uuid4().hex[:8]
    username = f"res_api_{suffix}"
    password = f"ResEval!{suffix}9"
    email = f"{username}@example.invalid"

    _, csrf_resp, _ = http_json(opener, "GET", f"{base_url}/api/auth/csrf-token")
    csrf_token = csrf_resp.get("csrf_token", "")

    st_signup, resp_signup, _ = http_json(
        opener,
        "POST",
        f"{base_url}/api/auth/signup",
        payload={
            "full_name": "Research Benchmark User",
            "username": username,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
        headers={"X-CSRFToken": csrf_token},
    )
    if st_signup not in (200, 201):
        raise RuntimeError(f"Signup failed ({st_signup}): {resp_signup}")
    csrf_token = resp_signup.get("csrf_token") or csrf_token

    st_login, resp_login, _ = http_json(
        opener,
        "POST",
        f"{base_url}/api/auth/login",
        payload={"identifier": username, "password": password},
        headers={"X-CSRFToken": csrf_token},
    )
    if st_login != 200:
        raise RuntimeError(f"Login failed ({st_login}): {resp_login}")
    csrf_token = resp_login.get("csrf_token") or csrf_token
    log_lines.append(f"Authenticated isolated synthetic user '{username}' successfully.")

    # 2. Create 1 synthetic benchmark claim synchronously so GET /claims/<id> and POST /verdict run cleanly
    fields = {
        "claimant_name": "Research Eval Claimant",
        "policy_number": f"POL-RES-{suffix.upper()}",
        "vehicle_number": "DL01RES9988",
        "accident_date": "2026-12-01",
        "claim_description": "Rear bumper scratch and minor dent reported during synthetic API benchmark validation.",
        "incident_location": "Synthetic Test Track",
    }
    pdf_bytes = build_minimal_pdf(
        f"Policy: {fields['policy_number']} Vehicle: {fields['vehicle_number']} Amount: 12500 INR"
    )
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
    req_claim = urllib.request.Request(
        f"{base_url}/api/claims?sync=true&auto_verify=true",
        data=mp_body,
        headers={"Content-Type": mp_ctype, "X-CSRFToken": csrf_token},
        method="POST",
    )
    with opener.open(req_claim, timeout=60) as resp:
        claim_resp = json.loads(resp.read().decode("utf-8"))
    claim_id = claim_resp["claim_id"]
    log_lines.append(f"Created isolated seed claim '{claim_id}' for read/verdict API benchmarks.")

    pre_stats = capture_docker_snapshot()

    workloads = [
        {
            "name": "GET /api/health/ready",
            "method": "GET",
            "url": f"{base_url}/api/health/ready",
            "use_auth": False,
            "payload": None,
            "concurrency_levels": [1, 2, 4],
            "requests_per_run": 30,
        },
        {
            "name": "GET /api/claims/<id>",
            "method": "GET",
            "url": f"{base_url}/api/claims/{claim_id}",
            "use_auth": True,
            "payload": None,
            "concurrency_levels": [1, 2, 4],
            "requests_per_run": 30,
        },
        {
            "name": "POST /api/claims/<id>/verdict",
            "method": "POST",
            "url": f"{base_url}/api/claims/{claim_id}/verdict",
            "use_auth": True,
            "payload": {"force": True},
            "concurrency_levels": [1, 2],
            "requests_per_run": 6,
        },
    ]

    raw_rows: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []

    for wl in workloads:
        # Warm-up before timing this endpoint
        run_concurrent_requests(
            workload_name=wl["name"],
            method=wl["method"],
            url=wl["url"],
            concurrency=1,
            total_requests=int(cfg["warmup_requests"]),
            base_jar=jar if wl["use_auth"] else None,
            csrf_token=csrf_token if wl["use_auth"] else None,
            payload=wl["payload"],
            timeout=float(cfg["timeout_seconds"]),
        )

        for conc in wl["concurrency_levels"]:
            run_mean_latencies: List[float] = []
            run_throughputs: List[float] = []
            pooled_latencies: List[float] = []
            total_reqs = 0
            success_reqs = 0
            error_reqs = 0
            timeout_reqs = 0
            status_counts: Dict[str, int] = {}

            for run_idx in range(1, int(cfg["repeated_runs"]) + 1):
                batch_res, wall_s = run_concurrent_requests(
                    workload_name=wl["name"],
                    method=wl["method"],
                    url=wl["url"],
                    concurrency=conc,
                    total_requests=wl["requests_per_run"],
                    base_jar=jar if wl["use_auth"] else None,
                    csrf_token=csrf_token if wl["use_auth"] else None,
                    payload=wl["payload"],
                    timeout=float(cfg["timeout_seconds"]),
                )
                lats = [r["latency_ms"] for r in batch_res]
                run_mean_latencies.append(statistics.mean(lats))
                run_throughputs.append(len(batch_res) / wall_s if wall_s > 0 else 0.0)
                pooled_latencies.extend(lats)

                for r in batch_res:
                    total_reqs += 1
                    sc_key = str(r["status_code"])
                    status_counts[sc_key] = status_counts.get(sc_key, 0) + 1
                    if r["success"]:
                        success_reqs += 1
                    else:
                        error_reqs += 1
                    if r["timed_out"]:
                        timeout_reqs += 1
                    raw_rows.append({
                        "experiment_id": exp_id,
                        "workload": wl["name"],
                        "concurrency": conc,
                        "run": run_idx,
                        "request_idx": r["idx"],
                        "status_code": r["status_code"],
                        "latency_ms": r["latency_ms"],
                        "success": r["success"],
                        "timed_out": r["timed_out"],
                    })

            mean_pooled = statistics.mean(pooled_latencies)
            std_pooled = statistics.stdev(pooled_latencies) if len(pooled_latencies) > 1 else 0.0
            entry = {
                "workload": wl["name"],
                "concurrency": conc,
                "repeated_runs": int(cfg["repeated_runs"]),
                "requests_per_run": wl["requests_per_run"],
                "total_requests": total_reqs,
                "successful_requests": success_reqs,
                "http_error_count": error_reqs,
                "timeout_count": timeout_reqs,
                "error_rate_percent": round((error_reqs / total_reqs) * 100.0, 3) if total_reqs else 0.0,
                "status_code_counts": status_counts,
                "pooled_latency_ms": {
                    "mean": round(mean_pooled, 4),
                    "std": round(std_pooled, 4),
                    "p50": round(percentile(pooled_latencies, 50), 4),
                    "p95": round(percentile(pooled_latencies, 95), 4),
                    "p99": round(percentile(pooled_latencies, 99), 4),
                    "min": round(min(pooled_latencies), 4),
                    "max": round(max(pooled_latencies), 4),
                },
                "run_level_mean_latency_ms": summarize_with_ci(run_mean_latencies),
                "run_level_throughput_rps": summarize_with_ci(run_throughputs),
            }
            summaries.append(entry)
            log_lines.append(
                f"{wl['name']} [c={conc}]: p50={entry['pooled_latency_ms']['p50']}ms, "
                f"p95={entry['pooled_latency_ms']['p95']}ms, p99={entry['pooled_latency_ms']['p99']}ms, "
                f"rps={entry['run_level_throughput_rps']['mean']}±{entry['run_level_throughput_rps']['std']}, "
                f"ok={success_reqs}/{total_reqs}"
            )

    post_stats = capture_docker_snapshot()
    finished_at = datetime.now(timezone.utc).isoformat()
    log_lines.append(f"[{finished_at}] Finished {exp_id}")

    raw_csv_path = RESULTS_DIR / "exp_05b_api_perf_raw.csv"
    with raw_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "experiment_id",
                "workload",
                "concurrency",
                "run",
                "request_idx",
                "status_code",
                "latency_ms",
                "success",
                "timed_out",
            ],
        )
        writer.writeheader()
        writer.writerows(raw_rows)

    result_obj = {
        "experiment_id": exp_id,
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "base_url": base_url,
        "synthetic_user": username,
        "seed_claim_id": claim_id,
        "config": cfg,
        "docker_stats_before": pre_stats,
        "docker_stats_after": post_stats,
        "summaries": summaries,
    }
    json_path = RESULTS_DIR / "exp_05b_api_perf.json"
    json_path.write_text(json.dumps(result_obj, indent=2), encoding="utf-8")
    (LOGS_DIR / "exp_05b_api_perf.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8")) if REGISTRY_PATH.exists() else {"experiments": {}}
    reg.setdefault("experiments", {})[exp_id] = {
        "experiment_id": exp_id,
        "type": "api_latency_and_throughput",
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "status": "COMPLETED",
        "outputs": [
            "research/results/exp_05b_api_perf.json",
            "research/results/exp_05b_api_perf_raw.csv",
            "research/logs/exp_05b_api_perf.log",
        ],
    }
    REGISTRY_PATH.write_text(json.dumps(reg, indent=2), encoding="utf-8")
    print(f"Saved {json_path}")


if __name__ == "__main__":
    main()
