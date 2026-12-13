"""Phase 5 (EXP-05A): Local YOLOv8 checkpoint latency, memory footprint, and baseline audit."""
from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import math
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

os.environ.setdefault("MPLCONFIGDIR", str(Path(tempfile.gettempdir()) / "claimsense_mpl"))

import numpy as np  # type: ignore
import psutil  # type: ignore
from ultralytics import YOLO  # type: ignore

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = REPO_ROOT / "research" / "configs" / "experiment_suite.json"
RESULTS_DIR = REPO_ROOT / "research" / "results"
LOGS_DIR = REPO_ROOT / "research" / "logs"
REGISTRY_PATH = RESULTS_DIR / "experiment_registry.json"

# Two-tailed 95% Student's t critical values by degrees of freedom (df = n - 1)
T_CRITICAL_95 = {
    1: 12.706204736432095,
    2: 4.302652729911275,
    3: 3.182446305284263,
    4: 2.7764451051977987,
    5: 2.5705818366147395,
    9: 2.2621571627409915,
    14: 2.1447866879169273,
    29: 2.045229642132703,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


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
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def make_synthetic_vehicle_image(seed: int, size: int = 640) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = rng.integers(35, 220, size=(size, size, 3), dtype=np.uint8)
    # Add structured high-contrast blocks mimicking vehicle panels & edges
    img[160:480, 120:520] = np.clip(img[160:480, 120:520].astype(np.int16) - 25, 0, 255).astype(np.uint8)
    img[220:320, 200:440] = rng.integers(100, 160, size=(100, 240, 3), dtype=np.uint8)
    return img


def get_pkg_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except Exception:
        return "unknown"


def update_registry(exp_id: str, entry: Dict[str, Any]) -> None:
    if REGISTRY_PATH.exists():
        reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    else:
        reg = {"project": "ClaimSense AI", "experiments": {}}
    reg.setdefault("experiments", {})[exp_id] = entry
    REGISTRY_PATH.write_text(json.dumps(reg, indent=2), encoding="utf-8")


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["model_eval"]
    seed = int(json.loads(CONFIG_PATH.read_text(encoding="utf-8")).get("seed", 42))
    exp_id = cfg["experiment_id"]
    started_at = datetime.now(timezone.utc).isoformat()

    log_lines: List[str] = [
        f"[{started_at}] Starting {exp_id}",
        f"Config: device={cfg['device']}, imgsz={cfg['imgsz']}, conf={cfg['conf']}, iou={cfg['iou']}, "
        f"warmup={cfg['warmup_runs']}, runs={cfg['repeated_runs']}x{cfg['measured_iterations_per_run']}",
    ]

    proc = psutil.Process()
    raw_rows: List[Dict[str, Any]] = []
    model_summaries: List[Dict[str, Any]] = []

    for rel_ckpt in cfg["checkpoints"]:
        ckpt_path = REPO_ROOT / rel_ckpt
        if not ckpt_path.exists():
            msg = f"Missing checkpoint: {rel_ckpt}"
            log_lines.append(msg)
            model_summaries.append({"checkpoint": rel_ckpt, "status": "MISSING"})
            continue

        ckpt_sha = sha256_file(ckpt_path)
        size_bytes = ckpt_path.stat().st_size
        rss_before_mb = proc.memory_info().rss / (1024 * 1024)

        t_load_start = time.perf_counter()
        yolo = YOLO(str(ckpt_path))
        load_ms = (time.perf_counter() - t_load_start) * 1000.0
        rss_after_load_mb = proc.memory_info().rss / (1024 * 1024)

        total_params = sum(p.numel() for p in yolo.model.parameters())
        layer_count = len(list(yolo.model.modules()))
        class_names = dict(yolo.names) if isinstance(yolo.names, dict) else {i: n for i, n in enumerate(yolo.names)}

        # Warm-up passes (excluded from measured statistics)
        warm_img = make_synthetic_vehicle_image(seed, int(cfg["imgsz"]))
        for _ in range(int(cfg["warmup_runs"])):
            yolo.predict(
                source=warm_img,
                imgsz=int(cfg["imgsz"]),
                conf=float(cfg["conf"]),
                iou=float(cfg["iou"]),
                device=cfg["device"],
                verbose=False,
            )

        run_means_ms: List[float] = []
        all_wall_ms: List[float] = []
        all_infer_ms: List[float] = []
        rss_peak_mb = proc.memory_info().rss / (1024 * 1024)

        for run_idx in range(1, int(cfg["repeated_runs"]) + 1):
            run_wall_times: List[float] = []
            for iter_idx in range(1, int(cfg["measured_iterations_per_run"]) + 1):
                img = make_synthetic_vehicle_image(seed + run_idx * 100 + iter_idx, int(cfg["imgsz"]))
                t0 = time.perf_counter()
                preds = yolo.predict(
                    source=img,
                    imgsz=int(cfg["imgsz"]),
                    conf=float(cfg["conf"]),
                    iou=float(cfg["iou"]),
                    device=cfg["device"],
                    verbose=False,
                )
                wall_ms = (time.perf_counter() - t0) * 1000.0
                speed = preds[0].speed if preds and hasattr(preds[0], "speed") else {}
                rss_now_mb = proc.memory_info().rss / (1024 * 1024)
                rss_peak_mb = max(rss_peak_mb, rss_now_mb)

                run_wall_times.append(wall_ms)
                all_wall_ms.append(wall_ms)
                all_infer_ms.append(float(speed.get("inference", wall_ms)))

                raw_rows.append({
                    "experiment_id": exp_id,
                    "checkpoint": rel_ckpt,
                    "run": run_idx,
                    "iteration": iter_idx,
                    "wall_ms": round(wall_ms, 4),
                    "preprocess_ms": round(float(speed.get("preprocess", 0.0)), 4),
                    "inference_ms": round(float(speed.get("inference", 0.0)), 4),
                    "postprocess_ms": round(float(speed.get("postprocess", 0.0)), 4),
                    "rss_mb": round(rss_now_mb, 2),
                })

            run_mean = statistics.mean(run_wall_times)
            run_means_ms.append(run_mean)

        wall_run_summary = summarize_with_ci(run_means_ms)
        mean_wall = statistics.mean(all_wall_ms)
        mean_infer = statistics.mean(all_infer_ms)

        model_entry = {
            "checkpoint": rel_ckpt,
            "sha256": ckpt_sha,
            "file_size_bytes": size_bytes,
            "file_size_mb": round(size_bytes / (1024 * 1024), 4),
            "parameter_count": int(total_params),
            "module_count": int(layer_count),
            "num_classes": len(class_names),
            "class_names": class_names,
            "load_time_ms": round(load_ms, 2),
            "rss_before_load_mb": round(rss_before_mb, 2),
            "rss_after_load_mb": round(rss_after_load_mb, 2),
            "rss_peak_mb": round(rss_peak_mb, 2),
            "rss_delta_mb": round(rss_after_load_mb - rss_before_mb, 2),
            "total_measured_inferences": len(all_wall_ms),
            "run_means_wall_ms": [round(x, 4) for x in run_means_ms],
            "run_level_wall_ms": wall_run_summary,
            "all_samples_wall_ms": {
                "mean": round(mean_wall, 4),
                "std": round(statistics.stdev(all_wall_ms), 4),
                "p50": round(percentile(all_wall_ms, 50), 4),
                "p95": round(percentile(all_wall_ms, 95), 4),
                "p99": round(percentile(all_wall_ms, 99), 4),
                "min": round(min(all_wall_ms), 4),
                "max": round(max(all_wall_ms), 4),
                "throughput_fps": round(1000.0 / mean_wall, 3) if mean_wall > 0 else 0.0,
            },
            "all_samples_yolo_inference_ms": {
                "mean": round(mean_infer, 4),
                "std": round(statistics.stdev(all_infer_ms), 4),
                "p50": round(percentile(all_infer_ms, 50), 4),
                "p95": round(percentile(all_infer_ms, 95), 4),
            },
        }
        model_summaries.append(model_entry)
        log_lines.append(
            f"Completed {rel_ckpt}: size={model_entry['file_size_mb']} MB, params={total_params}, "
            f"wall_mean={wall_run_summary['mean']}±{wall_run_summary['std']} ms, "
            f"p95={model_entry['all_samples_wall_ms']['p95']} ms, FPS={model_entry['all_samples_wall_ms']['throughput_fps']}"
        )

    # Load verified immutable historical accuracy benchmarks for comparison
    historical_benchmarks: Dict[str, Any] = {}
    for rel_rep in cfg["historical_reports"]:
        rp_path = REPO_ROOT / rel_rep
        if rp_path.exists():
            historical_benchmarks[rel_rep] = {
                "sha256": sha256_file(rp_path),
                "data": json.loads(rp_path.read_text(encoding="utf-8")),
            }

    finished_at = datetime.now(timezone.utc).isoformat()
    log_lines.append(f"[{finished_at}] Finished {exp_id}")

    raw_csv_path = RESULTS_DIR / "exp_05a_model_latency_raw.csv"
    with raw_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "experiment_id",
                "checkpoint",
                "run",
                "iteration",
                "wall_ms",
                "preprocess_ms",
                "inference_ms",
                "postprocess_ms",
                "rss_mb",
            ],
        )
        writer.writeheader()
        writer.writerows(raw_rows)

    output = {
        "experiment_id": exp_id,
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "seed": seed,
        "config": cfg,
        "software_versions": {
            "python": sys.version.split()[0],
            "torch": get_pkg_version("torch"),
            "ultralytics": get_pkg_version("ultralytics"),
            "numpy": get_pkg_version("numpy"),
            "psutil": get_pkg_version("psutil"),
        },
        "ground_truth_live_evaluation_status": "BLOCKED_IMAGES_NOT_AVAILABLE_LOCALLY",
        "ground_truth_blocked_reason": (
            "CarDD-4000 test (374 images) and CarDD-300 test (45 images) raw JPEG splits are excluded from "
            "this repository; historical verified evaluation metrics are preserved in reports/cardd4000/exp04_evaluation_results.json "
            "and reports/phase5/evaluation_results.json."
        ),
        "models": model_summaries,
        "historical_verified_benchmarks": historical_benchmarks,
    }

    summary_json_path = RESULTS_DIR / "exp_05a_model_eval.json"
    summary_json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    (LOGS_DIR / "exp_05a_model_eval.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    update_registry(
        exp_id,
        {
            "experiment_id": exp_id,
            "type": "model_inference_latency_and_footprint",
            "started_at_utc": started_at,
            "finished_at_utc": finished_at,
            "status": "COMPLETED_LATENCY_FOOTPRINT_WITH_GT_BLOCKED",
            "seed": seed,
            "outputs": [
                "research/results/exp_05a_model_eval.json",
                "research/results/exp_05a_model_latency_raw.csv",
                "research/logs/exp_05a_model_eval.log",
            ],
        },
    )
    print(f"Saved {summary_json_path}")


if __name__ == "__main__":
    main()
