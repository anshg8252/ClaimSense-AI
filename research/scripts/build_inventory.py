"""Phase 5 Step 1: Research inventory, SHA-256 baseline capture, and hardware/software probe."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parents[2]
INVENTORY_DIR = REPO_ROOT / "research" / "inventory"
RESULTS_DIR = REPO_ROOT / "research" / "results"
LOGS_DIR = REPO_ROOT / "research" / "logs"

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def collect_versions() -> Dict[str, Any]:
    versions: Dict[str, Any] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_logical_count": os.cpu_count(),
    }
    try:
        import psutil  # type: ignore

        vm = psutil.virtual_memory()
        du = shutil.disk_usage(REPO_ROOT)
        versions["psutil"] = psutil.__version__
        versions["ram_total_gb"] = round(vm.total / (1024 ** 3), 2)
        versions["ram_available_gb"] = round(vm.available / (1024 ** 3), 2)
        versions["disk_free_gb"] = round(du.free / (1024 ** 3), 2)
        versions["disk_total_gb"] = round(du.total / (1024 ** 3), 2)
    except Exception as exc:
        versions["psutil_error"] = str(exc)

    for mod_name in (
        "torch",
        "torchvision",
        "ultralytics",
        "cv2",
        "flask",
        "sqlalchemy",
        "redis",
        "PIL",
        "matplotlib",
        "docx",
        "reportlab",
        "fitz",
        "numpy",
    ):
        try:
            mod = __import__(mod_name)
            versions[mod_name] = getattr(mod, "__version__", "installed")
        except Exception:
            versions[mod_name] = "not_installed"

    try:
        import torch  # type: ignore

        versions["torch_cuda_available"] = bool(torch.cuda.is_available())
        versions["torch_cuda_device_count"] = int(torch.cuda.device_count()) if torch.cuda.is_available() else 0
    except Exception:
        versions["torch_cuda_available"] = False

    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            versions["host_gpu_nvidia_smi"] = proc.stdout.strip()
        else:
            versions["host_gpu_nvidia_smi"] = "unavailable"
    except Exception:
        versions["host_gpu_nvidia_smi"] = "unavailable"

    return versions


def inspect_checkpoints() -> List[Dict[str, Any]]:
    checkpoints: List[Dict[str, Any]] = []
    models_dir = REPO_ROOT / "models"
    if not models_dir.exists():
        return checkpoints
    for pt_file in sorted(models_dir.rglob("*.pt")):
        rel = pt_file.relative_to(REPO_ROOT).as_posix()
        checkpoints.append({
            "path": rel,
            "size_bytes": pt_file.stat().st_size,
            "size_mb": round(pt_file.stat().st_size / (1024 * 1024), 4),
            "sha256": sha256_file(pt_file),
            "immutable_preservation": rel == "models/cardd4000/yolov8s_best.pt",
        })
    return checkpoints


def inspect_datasets() -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    datasets_dir = REPO_ROOT / "datasets"
    if not datasets_dir.exists():
        return results

    for sub in sorted(p for p in datasets_dir.iterdir() if p.is_dir()):
        all_files = [f for f in sub.rglob("*") if f.is_file()]
        image_files = [f for f in all_files if f.suffix.lower() in IMAGE_EXTS]
        label_files = [f for f in all_files if f.suffix.lower() == ".txt" and "labels" in f.parts]
        yaml_files = [f.relative_to(REPO_ROOT).as_posix() for f in all_files if f.suffix.lower() in {".yaml", ".yml"}]
        results.append({
            "name": sub.name,
            "path": sub.relative_to(REPO_ROOT).as_posix(),
            "total_files": len(all_files),
            "image_files": len(image_files),
            "yolo_label_files": len(label_files),
            "yaml_configs": yaml_files,
            "live_eval_status": "AVAILABLE" if image_files else "BLOCKED_IMAGES_NOT_AVAILABLE_LOCALLY",
        })
    return results


def inspect_historical_reports() -> List[Dict[str, Any]]:
    reports: List[Dict[str, Any]] = []
    targets = [
        REPO_ROOT / "reports" / "cardd4000" / "exp04_evaluation_results.json",
        REPO_ROOT / "reports" / "phase5" / "evaluation_results.json",
        REPO_ROOT / "reports" / "phase5" / "evaluation_metrics.csv",
    ]
    for path in targets:
        if not path.exists():
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        entry: Dict[str, Any] = {
            "path": rel,
            "size_bytes": path.stat().st_size,
            "sha256": sha256_file(path),
            "immutable_preservation": True,
        }
        if path.suffix.lower() == ".json":
            with path.open("r", encoding="utf-8") as f:
                entry["summary_keys"] = sorted(list(json.load(f).keys()))
        reports.append(entry)
    return reports


def main() -> None:
    INVENTORY_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    generated_at = datetime.now(timezone.utc).isoformat()
    env = collect_versions()
    checkpoints = inspect_checkpoints()
    datasets = inspect_datasets()
    reports = inspect_historical_reports()

    inventory = {
        "generated_at_utc": generated_at,
        "repository_root": str(REPO_ROOT),
        "environment": env,
        "checkpoints": checkpoints,
        "datasets": datasets,
        "historical_reports": reports,
        "limitations_recorded": [
            "Raw CarDD-4000 and CarDD-300 image files are excluded from Git (.gitignore); only label files and manifests exist locally, so fresh ground-truth mAP/confusion-matrix runs are BLOCKED.",
            "Host has NVIDIA GeForce RTX 2050 (nvidia-smi), but active Python 3.11 environment has CPU-only PyTorch (+cpu), so live local inference runs execute on CPU.",
            "Statistical packages scipy and pandas are not installed; analysis uses Python stdlib statistics/math Student-t confidence intervals.",
        ],
    }

    inv_json_path = INVENTORY_DIR / "research_inventory.json"
    inv_json_path.write_text(json.dumps(inventory, indent=2), encoding="utf-8")

    registry_path = RESULTS_DIR / "experiment_registry.json"
    if not registry_path.exists():
        registry = {
            "project": "ClaimSense AI",
            "created_at_utc": generated_at,
            "baseline_immutable_hashes": {
                item["path"]: item["sha256"]
                for item in checkpoints + reports
                if item.get("immutable_preservation")
            },
            "experiments": {},
        }
        registry_path.write_text(json.dumps(registry, indent=2), encoding="utf-8")

    md_lines = [
        "# ClaimSense AI — Phase 5 Research Inventory",
        "",
        f"- **Generated (UTC):** `{generated_at}`",
        f"- **Python / Platform:** `{env['python']}` on `{env['platform']}`",
        f"- **CPU / RAM / Disk Free:** `{env.get('cpu_logical_count')} logical cores` / `{env.get('ram_total_gb')} GB RAM` / `{env.get('disk_free_gb')} GB free`",
        f"- **Host GPU (`nvidia-smi`):** `{env.get('host_gpu_nvidia_smi')}` (PyTorch CUDA active: `{env.get('torch_cuda_available')}`, torch `{env.get('torch')}`)",
        "",
        "## Model Checkpoints",
        "",
        "| Checkpoint Path | Size (MB) | SHA-256 | Immutable |",
        "|---|---:|---|---|",
    ]
    for cp in checkpoints:
        md_lines.append(
            f"| `{cp['path']}` | {cp['size_mb']:.2f} | `{cp['sha256']}` | {'YES' if cp['immutable_preservation'] else 'No'} |"
        )

    md_lines.extend([
        "",
        "## Local Dataset Directories",
        "",
        "| Dataset Directory | Total Files | Image Files | YOLO Labels | Status |",
        "|---|---:|---:|---:|---|",
    ])
    for ds in datasets:
        md_lines.append(
            f"| `{ds['name']}` | {ds['total_files']} | {ds['image_files']} | {ds['yolo_label_files']} | `{ds['live_eval_status']}` |"
        )

    md_lines.extend([
        "",
        "## Immutable Historical Reports",
        "",
        "| Report Path | Bytes | SHA-256 |",
        "|---|---:|---|",
    ])
    for rp in reports:
        md_lines.append(f"| `{rp['path']}` | {rp['size_bytes']} | `{rp['sha256']}` |")

    md_lines.extend([
        "",
        "## Recorded Methodological Limitations",
        "",
    ])
    for lim in inventory["limitations_recorded"]:
        md_lines.append(f"- {lim}")

    (INVENTORY_DIR / "RESEARCH_INVENTORY.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print(f"Inventory written to {inv_json_path}")


if __name__ == "__main__":
    main()
