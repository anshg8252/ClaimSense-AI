"""ClaimSense AI - CarDD-4000 YOLOv8n Training & Smoke Test Script.

Isolated training workflow for the full CarDD_4000 vehicle damage detection
dataset (6 classes: dent, scratch, crack, glass shatter, lamp broken, tire flat).

Outputs are kept isolated in the current repository/worktree under:
  - Smoke test:    runs/cardd4000/smoke_test/
  - Full training: runs/cardd4000/yolov8n_full/

Never modifies production weights (models/phase5/best.pt) or existing datasets.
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
DEFAULT_DATA_YAML = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml")
DEFAULT_PROD_MODEL = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt")
DEFAULT_BASE_WEIGHTS = WORKTREE_ROOT / "yolov8n.pt"


def sha256_file(path: Path) -> str | None:
    """Compute SHA-256 hex digest of a file if it exists."""
    if not path.exists():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


class GPUMonitor:
    """Background sampler polling nvidia-smi for GPU utilization, VRAM, and temp."""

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
        return {
            "sample_count": len(self.samples),
            "gpu_util_avg_pct": round(sum(gpu_utils) / len(gpu_utils), 2),
            "gpu_util_max_pct": round(max(gpu_utils), 2),
            "smi_vram_peak_mib": round(max(mem_used), 2),
            "smi_vram_total_mib": self.samples[0]["mem_total_mib"],
            "temp_min_c": round(min(temps), 1),
            "temp_max_c": round(max(temps), 1),
        }


def parse_results_csv(csv_path: Path) -> list[dict]:
    """Read Ultralytics results.csv into a list of stripped dicts."""
    if not csv_path.exists():
        return []
    rows = []
    with csv_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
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
    """Verify all training and validation loss fields are finite numbers."""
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


def build_train_kwargs(
    mode: str,
    data_yaml: Path,
    project_dir: Path,
    run_name: str,
    epochs: int,
    batch: int,
    workers: int,
    patience: int,
) -> dict:
    """Build explicit, documented Ultralytics training configuration."""
    return {
        "data": str(data_yaml),
        "epochs": epochs,
        "imgsz": 640,
        "batch": batch,
        "workers": workers,
        "device": 0,
        "amp": True,
        "seed": 42,
        "deterministic": True,
        "pretrained": True,
        # Optimizer & LR schedule: AdamW with lr0=0.001 and cosine decay is stable
        # for small-batch (batch=4) detection fine-tuning on 4 GB VRAM.
        "optimizer": "AdamW",
        "lr0": 0.001,
        "lrf": 0.01,
        "momentum": 0.9,
        "weight_decay": 0.0005,
        "cos_lr": True,
        "warmup_epochs": 3.0 if mode == "train" else 0.5,
        "patience": patience,
        # Damage-preserving augmentations (no vertical flips, shear, perspective, or erasing)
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
        "close_mosaic": 10 if epochs > 10 else 0,
        # Saving & logging
        "project": str(project_dir),
        "name": run_name,
        "exist_ok": True,
        "save": True,
        "save_period": 10 if mode == "train" else -1,
        "val": True,
        "plots": True,
        "cache": False,
        "verbose": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="CarDD-4000 YOLOv8n Trainer")
    parser.add_argument("--mode", choices=["smoke", "train"], required=True)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--patience", type=int, default=20)
    parser.add_argument("--resume", action="store_true", help="Resume from last.pt in target run dir")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA_YAML)
    parser.add_argument("--weights", type=Path, default=DEFAULT_BASE_WEIGHTS)
    args = parser.parse_args()

    if not torch.cuda.is_available():
        print("FATAL: CUDA is not available. Refusing to fall back to CPU.", file=sys.stderr)
        return 1

    if not args.data.exists():
        print(f"FATAL: data.yaml not found at {args.data}", file=sys.stderr)
        return 1

    if not args.weights.exists():
        print(f"FATAL: base weights not found at {args.weights}", file=sys.stderr)
        return 1

    epochs = args.epochs if args.epochs is not None else (2 if args.mode == "smoke" else 100)
    project_dir = WORKTREE_ROOT / "runs" / "cardd4000"
    run_name = "smoke_test" if args.mode == "smoke" else "yolov8n_full"
    run_dir = project_dir / run_name

    # Production safety verification before run
    prod_hash_before = sha256_file(DEFAULT_PROD_MODEL)

    print("=" * 72)
    print(f"CLAIMSENSE AI - CarDD-4000 YOLOv8n ({args.mode.upper()})")
    print("=" * 72)
    print(f"Worktree root : {WORKTREE_ROOT}")
    print(f"Output dir    : {run_dir}")
    print(f"Data YAML     : {args.data}")
    print(f"Base weights  : {args.weights}")
    print(f"GPU Device 0  : {torch.cuda.get_device_name(0)}")
    print(f"PyTorch / CUDA: {torch.__version__} / CUDA available={torch.cuda.is_available()}")
    print(f"Prod model    : {DEFAULT_PROD_MODEL} (SHA256={prod_hash_before})")

    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats(0)

    monitor = GPUMonitor(
        interval_sec=2.0 if args.mode == "smoke" else 10.0,
        log_csv=run_dir / "gpu_telemetry.csv",
    )
    monitor.start()

    start_time = time.perf_counter()
    if args.resume:
        last_pt = run_dir / "weights" / "last.pt"
        if not last_pt.exists():
            monitor.stop()
            print(f"FATAL: Cannot resume; {last_pt} does not exist.", file=sys.stderr)
            return 1
        print(f"Resuming from checkpoint: {last_pt}")
        model = YOLO(str(last_pt))
        model.train(resume=True)
    else:
        train_kwargs = build_train_kwargs(
            mode=args.mode,
            data_yaml=args.data,
            project_dir=project_dir,
            run_name=run_name,
            epochs=epochs,
            batch=args.batch,
            workers=args.workers,
            patience=args.patience,
        )
        print("Training kwargs:", json.dumps(train_kwargs, indent=2))
        model = YOLO(str(args.weights))
        model.train(**train_kwargs)

    duration_sec = time.perf_counter() - start_time
    smi_summary = monitor.stop()

    peak_alloc_mib = torch.cuda.max_memory_allocated(0) / (1024 ** 2)
    peak_res_mib = torch.cuda.max_memory_reserved(0) / (1024 ** 2)

    results_csv = run_dir / "results.csv"
    rows = parse_results_csv(results_csv)
    finite_ok, loss_issues = check_finite_losses(rows)

    best_pt = run_dir / "weights" / "best.pt"
    last_pt = run_dir / "weights" / "last.pt"
    best_exists = best_pt.exists()
    last_exists = last_pt.exists()

    prod_hash_after = sha256_file(DEFAULT_PROD_MODEL)
    prod_untouched = prod_hash_before == prod_hash_after

    summary = {
        "mode": args.mode,
        "status": "PASSED" if (finite_ok and best_exists and last_exists and prod_untouched) else "FAILED",
        "duration_sec": round(duration_sec, 2),
        "duration_min": round(duration_sec / 60.0, 2),
        "epochs_completed": len(rows),
        "batch_size": args.batch,
        "workers": args.workers,
        "torch_peak_alloc_mib": round(peak_alloc_mib, 2),
        "torch_peak_reserved_mib": round(peak_res_mib, 2),
        "gpu_smi_summary": smi_summary,
        "finite_losses": finite_ok,
        "loss_issues": loss_issues,
        "epoch_metrics": rows,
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
        "production_isolation": {
            "prod_model": str(DEFAULT_PROD_MODEL),
            "hash_before": prod_hash_before,
            "hash_after": prod_hash_after,
            "untouched": prod_untouched,
        },
    }

    summary_path = run_dir / f"{args.mode}_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print("\n" + "=" * 72)
    print(f"RUN SUMMARY SAVED: {summary_path}")
    print(f"Status: {summary['status']} | Duration: {summary['duration_sec']}s ({summary['duration_min']} min)")
    print(f"PyTorch Peak VRAM: alloc={peak_alloc_mib:.1f} MiB, reserved={peak_res_mib:.1f} MiB")
    print(f"nvidia-smi summary: {smi_summary}")
    print(f"Finite losses: {finite_ok} | best.pt={best_exists} | last.pt={last_exists} | prod_untouched={prod_untouched}")
    print("=" * 72)

    return 0 if summary["status"] == "PASSED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
