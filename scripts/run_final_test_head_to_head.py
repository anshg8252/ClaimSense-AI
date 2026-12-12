"""ClaimSense AI - Final Untouched Test-Set Head-to-Head Evaluation.

Compares:
  - Model A (Baseline YOLOv8n @ 640px): runs/cardd4000/yolov8n_full/weights/best.pt
  - Model B (EXP-04 YOLOv8s @ 640px):   runs/cardd4000/opt_exp04_n640/weights/best.pt

Strictly evaluates on CarDD_4000/test (374 images, 785 annotations) under
identical settings, verifies SHA-256 hashes before & after, benchmarks batch=1
latency/FPS on CUDA, and writes all deliverables to:
  reports/final_test_head_to_head/
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import statistics
import sys
import time
from pathlib import Path

import torch
from ultralytics import YOLO

WORKTREE_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = WORKTREE_ROOT / "reports" / "final_test_head_to_head"

MODEL_A_PT = WORKTREE_ROOT / "runs" / "cardd4000" / "yolov8n_full" / "weights" / "best.pt"
MODEL_A_EXPECTED_SHA = "b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e"

MODEL_B_PT = WORKTREE_ROOT / "runs" / "cardd4000" / "opt_exp04_n640" / "weights" / "best.pt"
MODEL_B_EXPECTED_SHA = "691be3124f59f17e621a4f35221c16386bb96d33b4e99a058611a24231dc8003"

PROD_PHASE5_PT = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt")

DATA_YAML = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml")
TEST_IMAGES_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\images")
TEST_LABELS_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\labels")

EXPECTED_CLASSES = {
    0: "dent",
    1: "scratch",
    2: "crack",
    3: "glass shatter",
    4: "lamp broken",
    5: "tire flat",
}

EVAL_SETTINGS = {
    "split": "test",
    "imgsz": 640,
    "batch": 4,
    "workers": 2,
    "conf": 0.001,
    "iou": 0.7,
    "device": 0,
    "half": True,
    "plots": True,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def verify_test_split() -> dict:
    imgs = sorted([p for p in TEST_IMAGES_DIR.iterdir() if p.is_file()])
    lbls = sorted([p for p in TEST_LABELS_DIR.iterdir() if p.is_file() and p.suffix == ".txt"])
    total_anns = 0
    per_class_gt = {name: 0 for name in EXPECTED_CLASSES.values()}
    for lp in lbls:
        for ln in lp.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            cid = int(ln.split()[0])
            if cid not in EXPECTED_CLASSES:
                raise ValueError(f"Unexpected class ID {cid} in {lp}")
            per_class_gt[EXPECTED_CLASSES[cid]] += 1
            total_anns += 1

    if len(imgs) != 374 or len(lbls) != 374 or total_anns != 785:
        raise RuntimeError(
            f"Test split verification failed: images={len(imgs)} (exp 374), "
            f"labels={len(lbls)} (exp 374), anns={total_anns} (exp 785)"
        )
    return {
        "num_images": len(imgs),
        "num_labels": len(lbls),
        "num_annotations": total_anns,
        "per_class_annotations": per_class_gt,
    }


def extract_cm_fp_fn(cm_matrix: list[list[float]], names: dict[int, str]) -> dict:
    """Compute per-class TP, FP (background + other-class), FN (missed + misclassified) from Ultralytics CM.
    Rows = predicted [0..nc-1, background], Cols = true [0..nc-1, background].
    """
    nc = len(names)
    per_class_counts = {}
    totals = {
        "tp": 0,
        "fp_total": 0,
        "fp_from_background": 0,
        "fp_from_other_classes": 0,
        "fn_total": 0,
        "fn_missed_to_background": 0,
        "fn_misclassified": 0,
        "gt_total": 0,
    }

    for cid in range(nc):
        cname = names[cid]
        tp = int(round(cm_matrix[cid][cid]))
        col_sum = int(round(sum(cm_matrix[r][cid] for r in range(nc + 1))))
        row_sum = int(round(sum(cm_matrix[cid][c] for c in range(nc + 1))))

        fn_bg = int(round(cm_matrix[nc][cid]))
        fn_mis = (col_sum - tp) - fn_bg
        fn_tot = col_sum - tp

        fp_bg = int(round(cm_matrix[cid][nc]))
        fp_other = (row_sum - tp) - fp_bg
        fp_tot = row_sum - tp

        per_class_counts[cname] = {
            "gt_instances": col_sum,
            "tp": tp,
            "fp_total": fp_tot,
            "fp_from_background": fp_bg,
            "fp_from_other_classes": fp_other,
            "fn_total": fn_tot,
            "fn_missed_to_background": fn_bg,
            "fn_misclassified": fn_mis,
        }
        totals["tp"] += tp
        totals["fp_total"] += fp_tot
        totals["fp_from_background"] += fp_bg
        totals["fp_from_other_classes"] += fp_other
        totals["fn_total"] += fn_tot
        totals["fn_missed_to_background"] += fn_bg
        totals["fn_misclassified"] += fn_mis
        totals["gt_total"] += col_sum

    return {"per_class": per_class_counts, "totals": totals}


def extract_eval_results(metrics_obj) -> dict:
    names = {int(k): str(v) for k, v in metrics_obj.names.items()}
    box = metrics_obj.box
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

    cm_raw = metrics_obj.confusion_matrix.matrix.tolist()
    fp_fn = extract_cm_fp_fn(cm_raw, names)
    return {
        "overall": {
            "precision": round(float(box.mp), 5),
            "recall": round(float(box.mr), 5),
            "mAP50": round(float(box.map50), 5),
            "mAP50_95": round(float(box.map), 5),
            "fitness": round(float(metrics_obj.fitness), 5),
        },
        "per_class": per_class,
        "val_speed_ms_per_img": {k: round(float(v), 3) for k, v in metrics_obj.speed.items()},
        "confusion_matrix_labels": [names[i] for i in range(len(names))] + ["background"],
        "confusion_matrix_raw": cm_raw,
        "fp_fn_breakdown": fp_fn,
    }


def benchmark_batch1_latency(pt_path: Path, image_paths: list[Path]) -> dict:
    """Measure steady-state batch=1 CUDA latency (mean, median, P95, FPS) across all 374 test images."""
    model = YOLO(str(pt_path))
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats(0)

    # 10-image warmup
    for p in image_paths[:10]:
        model.predict(source=str(p), imgsz=640, conf=0.25, iou=0.7, device=0, half=True, verbose=False)
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats(0)

    wall_lat_ms = []
    pre_ms, inf_ms, post_ms = [], [], []
    total_dets = 0

    t_start = time.perf_counter()
    for p in image_paths:
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        res = model.predict(source=str(p), imgsz=640, conf=0.25, iou=0.7, device=0, half=True, verbose=False)
        torch.cuda.synchronize()
        t1 = time.perf_counter()

        wall_lat_ms.append((t1 - t0) * 1000.0)
        r0 = res[0]
        pre_ms.append(float(r0.speed["preprocess"]))
        inf_ms.append(float(r0.speed["inference"]))
        post_ms.append(float(r0.speed["postprocess"]))
        if r0.boxes is not None:
            total_dets += len(r0.boxes)
    t_end = time.perf_counter()

    total_s = t_end - t_start
    sorted_wall = sorted(wall_lat_ms)
    sorted_inf = sorted(inf_ms)
    p95_idx = min(len(sorted_wall) - 1, int(round(0.95 * (len(sorted_wall) - 1))))

    peak_alloc_mib = round(torch.cuda.max_memory_allocated(0) / (1024 ** 2), 2)
    peak_res_mib = round(torch.cuda.max_memory_reserved(0) / (1024 ** 2), 2)

    return {
        "conditions": "batch=1, imgsz=640, conf=0.25, iou=0.7, device=0, half=True, 10-img warmup",
        "num_images": len(image_paths),
        "total_wall_sec": round(total_s, 3),
        "fps_batch1": round(len(image_paths) / total_s, 2),
        "wall_latency_mean_ms": round(statistics.mean(wall_lat_ms), 2),
        "wall_latency_median_ms": round(statistics.median(wall_lat_ms), 2),
        "wall_latency_p95_ms": round(sorted_wall[p95_idx], 2),
        "yolo_preprocess_mean_ms": round(statistics.mean(pre_ms), 2),
        "yolo_inference_mean_ms": round(statistics.mean(inf_ms), 2),
        "yolo_inference_median_ms": round(statistics.median(inf_ms), 2),
        "yolo_inference_p95_ms": round(sorted_inf[p95_idx], 2),
        "yolo_postprocess_mean_ms": round(statistics.mean(post_ms), 2),
        "total_detections_conf025": total_dets,
        "cuda_peak_alloc_mib": peak_alloc_mib,
        "cuda_peak_reserved_mib": peak_res_mib,
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Strict Pre-Evaluation Verification
    if not torch.cuda.is_available():
        print("FATAL: CUDA not available.", file=sys.stderr)
        return 1

    for label, pt_path, exp_sha in [
        ("Model A (Baseline YOLOv8n)", MODEL_A_PT, MODEL_A_EXPECTED_SHA),
        ("Model B (EXP-04 YOLOv8s)", MODEL_B_PT, MODEL_B_EXPECTED_SHA),
    ]:
        if not pt_path.exists():
            print(f"FATAL: Missing {label} at {pt_path}", file=sys.stderr)
            return 1
        actual_sha = sha256_file(pt_path)
        if actual_sha != exp_sha:
            print(f"FATAL: SHA-256 mismatch for {label}: got {actual_sha}, expected {exp_sha}", file=sys.stderr)
            return 1

    prod_sha_before = sha256_file(PROD_PHASE5_PT) if PROD_PHASE5_PT.exists() else None

    test_split_info = verify_test_split()
    print(f"Test split verified: {test_split_info['num_images']} images, {test_split_info['num_annotations']} annotations")

    model_a = YOLO(str(MODEL_A_PT))
    model_b = YOLO(str(MODEL_B_PT))

    names_a = {int(k): str(v) for k, v in model_a.names.items()}
    names_b = {int(k): str(v) for k, v in model_b.names.items()}
    if names_a != EXPECTED_CLASSES or names_b != EXPECTED_CLASSES:
        print(f"FATAL: Class mapping mismatch: A={names_a}, B={names_b}, expected={EXPECTED_CLASSES}", file=sys.stderr)
        return 1

    print("Both checkpoints verified (SHA-256 & 6-class mapping match).")
    print("GPU:", torch.cuda.get_device_name(0), "| PyTorch:", torch.__version__)

    # 2. Identical Test-Set Evaluations
    print("\n[1/3] Evaluating Model A (Baseline YOLOv8n @ 640px) on untouched test split...")
    eval_a_obj = model_a.val(data=str(DATA_YAML), project=str(OUT_DIR), name="model_a_eval", exist_ok=True, **EVAL_SETTINGS)
    res_a = extract_eval_results(eval_a_obj)

    print("\n[2/3] Evaluating Model B (EXP-04 YOLOv8s @ 640px) on untouched test split...")
    eval_b_obj = model_b.val(data=str(DATA_YAML), project=str(OUT_DIR), name="model_b_eval", exist_ok=True, **EVAL_SETTINGS)
    res_b = extract_eval_results(eval_b_obj)

    # Copy confusion matrices cleanly to top-level OUT_DIR
    for src, dst_name in [
        (OUT_DIR / "model_a_eval" / "confusion_matrix.png", "cm_model_a_baseline.png"),
        (OUT_DIR / "model_a_eval" / "confusion_matrix_normalized.png", "cm_model_a_baseline_normalized.png"),
        (OUT_DIR / "model_b_eval" / "confusion_matrix.png", "cm_model_b_exp04.png"),
        (OUT_DIR / "model_b_eval" / "confusion_matrix_normalized.png", "cm_model_b_exp04_normalized.png"),
    ]:
        if src.exists():
            shutil.copy2(src, OUT_DIR / dst_name)

    # 3. Latency & FPS Benchmark at batch=1
    test_images = sorted([p for p in TEST_IMAGES_DIR.iterdir() if p.is_file()])
    print(f"\n[3/3] Benchmarking batch=1 CUDA latency across {len(test_images)} test images...")
    lat_a = benchmark_batch1_latency(MODEL_A_PT, test_images)
    lat_b = benchmark_batch1_latency(MODEL_B_PT, test_images)

    # 4. Compute Absolute Percentage-Point Deltas (EXP-04 - Baseline) * 100
    overall_pp = {
        k: round((res_b["overall"][k] - res_a["overall"][k]) * 100.0, 2)
        for k in ["precision", "recall", "mAP50", "mAP50_95"]
    }

    per_class_comparison = []
    csv_path = OUT_DIR / "per_class_comparison.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "class_id", "class_name", "gt_instances",
            "baseline_precision", "exp04_precision", "precision_delta_pp",
            "baseline_recall", "exp04_recall", "recall_delta_pp",
            "baseline_ap50", "exp04_ap50", "ap50_delta_pp",
            "baseline_ap50_95", "exp04_ap50_95", "ap50_95_delta_pp",
            "baseline_tp", "exp04_tp",
            "baseline_fp_total", "exp04_fp_total",
            "baseline_fn_total", "exp04_fn_total",
            "winner_ap50", "winner_ap50_95",
        ])
        for cid in range(len(EXPECTED_CLASSES)):
            cname = EXPECTED_CLASSES[cid]
            pa = res_a["per_class"][cname]
            pb = res_b["per_class"][cname]
            fa = res_a["fp_fn_breakdown"]["per_class"][cname]
            fb = res_b["fp_fn_breakdown"]["per_class"][cname]

            row = {
                "class_id": cid,
                "class_name": cname,
                "gt_instances": fa["gt_instances"],
                "baseline_precision": pa["precision"],
                "exp04_precision": pb["precision"],
                "precision_delta_pp": round((pb["precision"] - pa["precision"]) * 100.0, 2),
                "baseline_recall": pa["recall"],
                "exp04_recall": pb["recall"],
                "recall_delta_pp": round((pb["recall"] - pa["recall"]) * 100.0, 2),
                "baseline_ap50": pa["ap50"],
                "exp04_ap50": pb["ap50"],
                "ap50_delta_pp": round((pb["ap50"] - pa["ap50"]) * 100.0, 2),
                "baseline_ap50_95": pa["ap50_95"],
                "exp04_ap50_95": pb["ap50_95"],
                "ap50_95_delta_pp": round((pb["ap50_95"] - pa["ap50_95"]) * 100.0, 2),
                "baseline_tp": fa["tp"],
                "exp04_tp": fb["tp"],
                "baseline_fp_total": fa["fp_total"],
                "exp04_fp_total": fb["fp_total"],
                "baseline_fn_total": fa["fn_total"],
                "exp04_fn_total": fb["fn_total"],
                "winner_ap50": "EXP-04" if pb["ap50"] > pa["ap50"] else ("Baseline" if pa["ap50"] > pb["ap50"] else "Tie"),
                "winner_ap50_95": "EXP-04" if pb["ap50_95"] > pa["ap50_95"] else ("Baseline" if pa["ap50_95"] > pb["ap50_95"] else "Tie"),
            }
            per_class_comparison.append(row)
            writer.writerow([row[k] for k in row.keys()])

    # 5. Post-Evaluation Integrity Check
    sha_a_after = sha256_file(MODEL_A_PT)
    sha_b_after = sha256_file(MODEL_B_PT)
    prod_sha_after = sha256_file(PROD_PHASE5_PT) if PROD_PHASE5_PT.exists() else None

    if sha_a_after != MODEL_A_EXPECTED_SHA or sha_b_after != MODEL_B_EXPECTED_SHA:
        raise RuntimeError("Post-evaluation checkpoint SHA-256 verification failed!")

    payload = {
        "evaluation_settings": EVAL_SETTINGS,
        "hardware": {
            "gpu": torch.cuda.get_device_name(0),
            "pytorch": torch.__version__,
        },
        "dataset": {
            "data_yaml": str(DATA_YAML),
            "split": "test",
            **test_split_info,
        },
        "checkpoints": {
            "model_a_baseline": {
                "architecture": "YOLOv8n",
                "imgsz": 640,
                "path": str(MODEL_A_PT),
                "size_bytes": MODEL_A_PT.stat().st_size,
                "sha256_before": MODEL_A_EXPECTED_SHA,
                "sha256_after": sha_a_after,
                "unchanged": sha_a_after == MODEL_A_EXPECTED_SHA,
            },
            "model_b_exp04": {
                "architecture": "YOLOv8s",
                "imgsz": 640,
                "path": str(MODEL_B_PT),
                "size_bytes": MODEL_B_PT.stat().st_size,
                "sha256_before": MODEL_B_EXPECTED_SHA,
                "sha256_after": sha_b_after,
                "unchanged": sha_b_after == MODEL_B_EXPECTED_SHA,
            },
            "production_phase5": {
                "path": str(PROD_PHASE5_PT),
                "sha256_before": prod_sha_before,
                "sha256_after": prod_sha_after,
                "unchanged": prod_sha_before == prod_sha_after,
            },
        },
        "model_a_results": res_a,
        "model_b_results": res_b,
        "overall_delta_pp_exp04_minus_baseline": overall_pp,
        "per_class_comparison": per_class_comparison,
        "latency_benchmark_batch1": {
            "model_a_baseline": lat_a,
            "model_b_exp04": lat_b,
        },
    }

    (OUT_DIR / "final_test_comparison.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("\nSaved JSON and CSV to:", OUT_DIR)
    print("Model A Overall:", json.dumps(res_a["overall"]))
    print("Model B Overall:", json.dumps(res_b["overall"]))
    print("Delta (pp)     :", json.dumps(overall_pp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
