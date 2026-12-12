"""ClaimSense AI - CarDD-4000 Controlled Optimization Runner (EXP-01 & EXP-02).

Executes isolated YOLOv8n optimization experiments at imgsz=800 on GPU 0:
  - exp01_smoke : 2-epoch VRAM & stability smoke test (imgsz=800, batch=4)
  - exp01       : EXP-01 Resolution Experiment (100 epochs, imgsz=800, batch=4)
  - exp02       : EXP-02 Crack-Preserving Augmentation (100 epochs, imgsz=800, batch=4)

Strict Safeguards:
  - Evaluates ONLY on the validation split ('val'). Never touches 'test'.
  - Stops safely on CUDA OutOfMemoryError without changing batch size.
  - Preserves baseline 640px and production checkpoints (verified via SHA-256).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
import threading
import time
from pathlib import Path

import torch
from ultralytics import YOLO

WORKTREE_ROOT = Path(__file__).resolve().parent.parent
DATA_YAML = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml")
BASE_WEIGHTS = WORKTREE_ROOT / "yolov8n.pt"
BASELINE_640_BEST = WORKTREE_ROOT / "runs" / "cardd4000" / "yolov8n_full" / "weights" / "best.pt"
PROD_PHASE5_BEST = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt")


def sha256_file(path: Path) -> str | None:
    if not path.exists():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


class GPUMonitor:
    """Polls nvidia-smi and logs GPU temp, utilization, VRAM, and power."""

    def __init__(self, interval_sec: float = 10.0, log_csv: Path | None = None):
        self.interval_sec = interval_sec
        self.log_csv = log_csv
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.samples: list[dict] = []

    def _poll(self) -> None:
        if self.log_csv is not None:
            self.log_csv.parent.mkdir(parents=True, exist_ok=True)
            if not self.log_csv.exists():
                self.log_csv.write_text(
                    "timestamp,gpu_util_pct,mem_util_pct,mem_used_mib,mem_total_mib,temp_c,power_w\n",
                    encoding="utf-8",
                )
        while not self._stop_event.is_set():
            try:
                res = subprocess.run(
                    [
                        "nvidia-smi",
                        "--query-gpu=utilization.gpu,utilization.memory,memory.used,memory.total,temperature.gpu,power.draw",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=5,
                )
                line = res.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in line.split(",")]
                sample = {
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "gpu_util_pct": float(parts[0]),
                    "mem_util_pct": float(parts[1]),
                    "mem_used_mib": float(parts[2]),
                    "mem_total_mib": float(parts[3]),
                    "temp_c": float(parts[4]),
                    "power_w": float(parts[5]) if parts[5] not in ("N/A", "[N/A]") else None,
                }
                self.samples.append(sample)
                if self.log_csv is not None:
                    with self.log_csv.open("a", encoding="utf-8") as f:
                        f.write(
                            f"{sample['timestamp']},{sample['gpu_util_pct']},{sample['mem_util_pct']},"
                            f"{sample['mem_used_mib']},{sample['mem_total_mib']},{sample['temp_c']},"
                            f"{'' if sample['power_w'] is None else sample['power_w']}\n"
                        )
            except Exception:
                pass
            self._stop_event.wait(self.interval_sec)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._poll, daemon=True)
        self._thread.start()

    def stop(self) -> dict:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        if not self.samples:
            return {"sample_count": 0}
        gpu_utils = [s["gpu_util_pct"] for s in self.samples]
        mem_used = [s["mem_used_mib"] for s in self.samples]
        temps = [s["temp_c"] for s in self.samples]
        pwrs = [s["power_w"] for s in self.samples if s["power_w"] is not None]
        return {
            "sample_count": len(self.samples),
            "gpu_util_avg_pct": round(sum(gpu_utils) / len(gpu_utils), 2),
            "gpu_util_max_pct": round(max(gpu_utils), 2),
            "smi_vram_peak_mib": round(max(mem_used), 2),
            "smi_vram_total_mib": self.samples[0]["mem_total_mib"],
            "temp_min_c": round(min(temps), 1),
            "temp_avg_c": round(sum(temps) / len(temps), 1),
            "temp_max_c": round(max(temps), 1),
            "power_avg_w": round(sum(pwrs) / len(pwrs), 1) if pwrs else None,
            "power_max_w": round(max(pwrs), 1) if pwrs else None,
        }


def parse_results_csv(csv_path: Path) -> list[dict]:
    if not csv_path.exists():
        return []
    rows = []
    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cleaned = {}
            for k, v in row.items():
                key = k.strip()
                val_s = v.strip()
                try:
                    cleaned[key] = float(val_s)
                except ValueError:
                    cleaned[key] = val_s
            rows.append(cleaned)
    return rows


def check_finite_losses(rows: list[dict]) -> tuple[bool, list[str]]:
    issues = []
    loss_keys = [
        "train/box_loss",
        "train/cls_loss",
        "train/dfl_loss",
        "val/box_loss",
        "val/cls_loss",
        "val/dfl_loss",
    ]
    if not rows:
        return False, ["results.csv has no epoch rows"]
    for idx, row in enumerate(rows, start=1):
        for key in loss_keys:
            val = row.get(key)
            if val is None or not isinstance(val, (int, float)) or not math.isfinite(val):
                issues.append(f"Epoch {idx} invalid {key}: {val}")
    return len(issues) == 0, issues


def build_exp_config(exp: str) -> tuple[str, Path | str, dict]:
    project_dir = WORKTREE_ROOT / "runs" / "cardd4000"
    common = {
        "data": str(DATA_YAML),
        "imgsz": 800,
        "batch": 4,
        "workers": 2,
        "device": 0,
        "amp": True,
        "seed": 42,
        "deterministic": True,
        "pretrained": True,
        "optimizer": "AdamW",
        "lr0": 0.001,
        "lrf": 0.01,
        "momentum": 0.9,
        "weight_decay": 0.0005,
        "cos_lr": True,
        "patience": 20,
        # Baseline damage-preserving defaults
        "hsv_h": 0.015,
        "hsv_s": 0.4,
        "hsv_v": 0.3,
        "degrees": 0.0,
        "translate": 0.1,
        "scale": 0.3,
        "shear": 0.0,
        "perspective": 0.0,
        "flipud": 0.0,
        "fliplr": 0.5,
        "mosaic": 1.0,
        "mixup": 0.0,
        "copy_paste": 0.0,
        "erasing": 0.0,
        "project": str(project_dir),
        "exist_ok": True,
        "save": True,
        "val": True,
        "plots": True,
        "cache": False,
        "verbose": True,
    }

    if exp == "exp01_smoke":
        run_name = "opt_exp01_smoke"
        weights = BASE_WEIGHTS
        cfg = {
            **common,
            "name": run_name,
            "epochs": 2,
            "warmup_epochs": 0.5,
            "close_mosaic": 0,
            "save_period": -1,
        }
    elif exp == "exp01":
        run_name = "opt_exp01_n800"
        weights = BASE_WEIGHTS
        cfg = {
            **common,
            "name": run_name,
            "epochs": 100,
            "warmup_epochs": 3.0,
            "close_mosaic": 10,
            "save_period": 10,
        }
    elif exp == "exp02":
        run_name = "opt_exp02_n800_crack_aug"
        weights = BASE_WEIGHTS
        cfg = {
            **common,
            "name": run_name,
            "epochs": 100,
            "warmup_epochs": 3.0,
            "mosaic": 0.5,
            "close_mosaic": 20,
            "scale": 0.2,
            "hsv_s": 0.3,
            "hsv_v": 0.25,
            "save_period": 10,
        }
    elif exp == "exp04_smoke":
        run_name = "opt_exp04_n640_smoke"
        weights = WORKTREE_ROOT / "yolov8s.pt"
        cfg = {
            **common,
            "imgsz": 640,
            "name": run_name,
            "epochs": 2,
            "warmup_epochs": 0.5,
            "close_mosaic": 0,
            "save_period": -1,
        }
    elif exp == "exp04":
        run_name = "opt_exp04_n640"
        weights = WORKTREE_ROOT / "yolov8s.pt"
        cfg = {
            **common,
            "imgsz": 640,
            "name": run_name,
            "epochs": 100,
            "warmup_epochs": 3.0,
            "close_mosaic": 10,
            "save_period": 10,
        }
    else:
        raise ValueError(f"Unsupported experiment: {exp}")
    return run_name, weights, cfg


def evaluate_val_only(best_pt: Path, run_dir: Path, imgsz: int = 800) -> dict:
    """Evaluates best.pt strictly on CarDD_4000/val (never touches test)."""
    model = YOLO(str(best_pt))
    m = model.val(
        data=str(DATA_YAML),
        split="val",
        imgsz=imgsz,
        batch=4,
        workers=2,
        device=0,
        plots=True,
        project=str(run_dir),
        name="eval_val",
        exist_ok=True,
    )
    names = m.names
    box = m.box
    per_class = {}
    for i, cls_idx in enumerate(box.ap_class_index):
        cid = int(cls_idx)
        cname = names[cid]
        p, r, ap50, ap = box.class_result(i)
        per_class[cname] = {
            "class_id": cid,
            "precision": round(float(p), 5),
            "recall": round(float(r), 5),
            "ap50": round(float(ap50), 5),
            "ap50_95": round(float(ap), 5),
        }
    cm = m.confusion_matrix.matrix.tolist() if getattr(m, "confusion_matrix", None) is not None else None
    return {
        "split": "val",
        "imgsz": imgsz,
        "overall": {
            "precision": round(float(box.mp), 5),
            "recall": round(float(box.mr), 5),
            "mAP50": round(float(box.map50), 5),
            "mAP50_95": round(float(box.map), 5),
            "fitness": round(float(m.fitness), 5),
        },
        "per_class": per_class,
        "speed_ms_per_img": {k: round(float(v), 3) for k, v in m.speed.items()},
        "confusion_matrix_labels": [names[i] for i in sorted(names.keys())] + ["background"],
        "confusion_matrix": cm,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="CarDD-4000 Controlled Optimization Runner")
    parser.add_argument("--exp", choices=["exp01_smoke", "exp01", "exp02", "exp04_smoke", "exp04"], required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    if not torch.cuda.is_available():
        print("FATAL: CUDA is not available. Refusing CPU fallback.", file=sys.stderr)
        return 1
    if not DATA_YAML.exists() or not BASE_WEIGHTS.exists():
        print("FATAL: Missing data.yaml or official yolov8n.pt.", file=sys.stderr)
        return 1

    baseline_sha_before = sha256_file(BASELINE_640_BEST)
    prod_sha_before = sha256_file(PROD_PHASE5_BEST)

    run_name, base_weights, train_kwargs = build_exp_config(args.exp)
    run_dir = WORKTREE_ROOT / "runs" / "cardd4000" / run_name
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 72)
    print(f"CLAIMSENSE AI - CONTROLLED OPTIMIZATION: {args.exp.upper()}")
    print("=" * 72)
    print(f"Output dir      : {run_dir}")
    print(f"Base weights    : {base_weights}")
    print(f"GPU Device 0    : {torch.cuda.get_device_name(0)}")
    print(f"Baseline 640 SHA: {baseline_sha_before}")
    print(f"Prod phase5 SHA : {prod_sha_before}")

    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats(0)

    monitor = GPUMonitor(
        interval_sec=2.0 if "smoke" in args.exp else 10.0,
        log_csv=run_dir / "gpu_telemetry.csv",
    )
    monitor.start()

    start_t = time.perf_counter()
    oom_error = None
    try:
        if args.resume:
            last_pt = run_dir / "weights" / "last.pt"
            if not last_pt.exists():
                monitor.stop()
                print(f"FATAL: Cannot resume; {last_pt} missing.", file=sys.stderr)
                return 1
            model = YOLO(str(last_pt))
            model.train(resume=True)
        else:
            print("Training kwargs:", json.dumps(train_kwargs, indent=2))
            model = YOLO(str(base_weights))
            model.train(**train_kwargs)
    except torch.cuda.OutOfMemoryError as exc:
        oom_error = str(exc)
        print(f"CUDA_OOM_ERROR: Stopping safely as instructed without changing batch size: {exc}", file=sys.stderr)
    except RuntimeError as exc:
        if "out of memory" in str(exc).lower():
            oom_error = str(exc)
            print(f"CUDA_OOM_ERROR: Stopping safely without changing batch size: {exc}", file=sys.stderr)
        else:
            monitor.stop()
            raise

    duration_sec = time.perf_counter() - start_t
    smi_summary = monitor.stop()
    peak_alloc_mib = torch.cuda.max_memory_allocated(0) / (1024 ** 2)
    peak_res_mib = torch.cuda.max_memory_reserved(0) / (1024 ** 2)

    if oom_error is not None:
        fail_report = {
            "exp": args.exp,
            "status": "FAILED_CUDA_OOM",
            "error": oom_error,
            "duration_sec": round(duration_sec, 2),
            "torch_peak_alloc_mib": round(peak_alloc_mib, 2),
            "torch_peak_reserved_mib": round(peak_res_mib, 2),
            "gpu_smi_summary": smi_summary,
        }
        (run_dir / f"{args.exp}_summary.json").write_text(json.dumps(fail_report, indent=2), encoding="utf-8")
        return 2

    rows = parse_results_csv(run_dir / "results.csv")
    finite_ok, loss_issues = check_finite_losses(rows)
    best_pt = run_dir / "weights" / "best.pt"
    last_pt = run_dir / "weights" / "last.pt"
    best_exists = best_pt.exists()
    last_exists = last_pt.exists()

    val_eval = None
    if args.exp in ("exp01", "exp02", "exp04") and best_exists:
        print(f"\nRunning standalone validation evaluation (split='val') on {best_pt}...")
        val_eval = evaluate_val_only(best_pt, run_dir, imgsz=int(train_kwargs["imgsz"]))

    baseline_sha_after = sha256_file(BASELINE_640_BEST)
    prod_sha_after = sha256_file(PROD_PHASE5_BEST)
    checkpoints_intact = (baseline_sha_before == baseline_sha_after) and (prod_sha_before == prod_sha_after)

    best_fit_row = max(rows, key=lambda r: 0.1 * r["metrics/mAP50(B)"] + 0.9 * r["metrics/mAP50-95(B)"]) if rows else None
    best_map50_row = max(rows, key=lambda r: r["metrics/mAP50(B)"]) if rows else None

    summary = {
        "exp": args.exp,
        "status": "PASSED" if (finite_ok and best_exists and last_exists and checkpoints_intact) else "FAILED",
        "duration_sec": round(duration_sec, 2),
        "duration_min": round(duration_sec / 60.0, 2),
        "epochs_completed": len(rows),
        "best_fitness_epoch": int(best_fit_row["epoch"]) if best_fit_row else None,
        "best_map50_epoch": int(best_map50_row["epoch"]) if best_map50_row else None,
        "torch_peak_alloc_mib": round(peak_alloc_mib, 2),
        "torch_peak_reserved_mib": round(peak_res_mib, 2),
        "gpu_smi_summary": smi_summary,
        "finite_losses": finite_ok,
        "loss_issues": loss_issues,
        "checkpoints": {
            "best_pt": str(best_pt),
            "best_exists": best_exists,
            "best_size_bytes": best_pt.stat().st_size if best_exists else 0,
            "best_sha256": sha256_file(best_pt),
            "last_pt": str(last_pt),
            "last_exists": last_exists,
            "last_size_bytes": last_pt.stat().st_size if last_exists else 0,
            "last_sha256": sha256_file(last_pt),
        },
        "safeguard_integrity": {
            "baseline_640_untouched": baseline_sha_before == baseline_sha_after,
            "prod_phase5_untouched": prod_sha_before == prod_sha_after,
        },
        "val_evaluation": val_eval,
        "epoch_metrics": rows,
    }

    summary_path = run_dir / f"{args.exp}_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSummary saved: {summary_path}")
    print(
        f"Status={summary['status']} | Duration={summary['duration_min']} min | "
        f"Epochs={summary['epochs_completed']} | BestEp={summary['best_fitness_epoch']} | "
        f"VRAM_alloc={peak_alloc_mib:.1f} MiB | VRAM_res={peak_res_mib:.1f} MiB | smi={smi_summary}"
    )
    if val_eval:
        print("Val overall:", json.dumps(val_eval["overall"], indent=2))
    return 0 if summary["status"] == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
