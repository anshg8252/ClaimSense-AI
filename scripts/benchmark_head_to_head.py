"""ClaimSense AI - Head-to-Head Benchmark: Production vs CarDD-4000 YOLOv8n.

Compares:
  1. Production model: C:\\Users\\ansh9\\Desktop\\Claimsense Ai\\models\\phase5\\best.pt
  2. New model:        runs/cardd4000/yolov8n_full/weights/best.pt

Evaluates both under identical parameters on the untouched CarDD_4000 test split
(374 images, 785 annotations) and saves all outputs under:
  runs/cardd4000/head_to_head_benchmark/
"""

from __future__ import annotations

import hashlib
import json
import statistics
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from ultralytics import YOLO

WORKTREE_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = WORKTREE_ROOT / "runs" / "cardd4000" / "head_to_head_benchmark"

PROD_PT = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt")
NEW_PT = WORKTREE_ROOT / "runs" / "cardd4000" / "yolov8n_full" / "weights" / "best.pt"
DATA_YAML = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml")
TEST_IMAGES_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\images")
TEST_LABELS_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\labels")

EVAL_PARAMS = {
    "split": "test",
    "imgsz": 640,
    "batch": 4,
    "workers": 2,
    "device": 0,
    "conf": 0.001,
    "iou": 0.7,
    "half": True,
    "plots": True,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def extract_metrics(metrics_obj) -> dict:
    names = metrics_obj.names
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

    cm = metrics_obj.confusion_matrix.matrix.tolist() if getattr(metrics_obj, "confusion_matrix", None) is not None else None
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
        "confusion_matrix_labels": [names[i] for i in sorted(names.keys())] + ["background"],
        "confusion_matrix": cm,
    }


def benchmark_single_image_latency(model: YOLO, image_paths: list[Path]) -> dict:
    """Measure steady-state batch=1 GPU latency & throughput across all test images."""
    # Warmup (10 images) to stabilize CUDA kernels & clocks
    for p in image_paths[:10]:
        model.predict(source=str(p), imgsz=640, conf=0.25, iou=0.7, device=0, half=True, verbose=False)
    torch.cuda.synchronize()

    wall_latencies_ms = []
    pre_ms, inf_ms, post_ms = [], [], []
    total_detections = 0

    t_all_start = time.perf_counter()
    for p in image_paths:
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        res = model.predict(source=str(p), imgsz=640, conf=0.25, iou=0.7, device=0, half=True, verbose=False)
        torch.cuda.synchronize()
        t1 = time.perf_counter()

        wall_latencies_ms.append((t1 - t0) * 1000.0)
        r0 = res[0]
        pre_ms.append(float(r0.speed["preprocess"]))
        inf_ms.append(float(r0.speed["inference"]))
        post_ms.append(float(r0.speed["postprocess"]))
        if r0.boxes is not None:
            total_detections += len(r0.boxes)
    t_all_end = time.perf_counter()

    total_wall_s = t_all_end - t_all_start
    sorted_lat = sorted(wall_latencies_ms)
    p95_idx = min(len(sorted_lat) - 1, int(0.95 * len(sorted_lat)))

    return {
        "num_images": len(image_paths),
        "total_wall_sec": round(total_wall_s, 3),
        "throughput_fps": round(len(image_paths) / total_wall_s, 2),
        "wall_latency_mean_ms": round(statistics.mean(wall_latencies_ms), 2),
        "wall_latency_median_ms": round(statistics.median(wall_latencies_ms), 2),
        "wall_latency_p95_ms": round(sorted_lat[p95_idx], 2),
        "yolo_preprocess_mean_ms": round(statistics.mean(pre_ms), 2),
        "yolo_inference_mean_ms": round(statistics.mean(inf_ms), 2),
        "yolo_postprocess_mean_ms": round(statistics.mean(post_ms), 2),
        "total_detections_conf025": total_detections,
    }


def select_representative_test_images(max_per_class: int = 2) -> list[dict]:
    class_names = {
        0: "dent",
        1: "scratch",
        2: "crack",
        3: "glass shatter",
        4: "lamp broken",
        5: "tire flat",
    }
    by_class: dict[int, list[tuple[Path, list[int]]]] = {c: [] for c in class_names}
    for lbl in sorted(TEST_LABELS_DIR.glob("*.txt")):
        lines = [ln.strip() for ln in lbl.read_text(encoding="utf-8").splitlines() if ln.strip()]
        cids = sorted({int(ln.split()[0]) for ln in lines})
        img_path = TEST_IMAGES_DIR / f"{lbl.stem}.jpg"
        if not img_path.exists():
            matches = list(TEST_IMAGES_DIR.glob(f"{lbl.stem}.*"))
            if not matches:
                continue
            img_path = matches[0]
        for cid in cids:
            if cid in by_class:
                by_class[cid].append((img_path, cids))

    selected = []
    seen = set()
    for cid in [5, 3, 4, 2, 0, 1]:
        picked = 0
        for img_path, cids in by_class[cid]:
            if img_path.name in seen:
                continue
            seen.add(img_path.name)
            selected.append(
                {
                    "image": img_path,
                    "target_class": class_names[cid],
                    "gt_classes": [class_names[c] for c in cids],
                }
            )
            picked += 1
            if picked >= max_per_class:
                break
    return selected


def save_side_by_side(prod_img: Path, new_img: Path, out_img: Path, title_left: str, title_right: str) -> None:
    im_l = cv2.imread(str(prod_img))
    im_r = cv2.imread(str(new_img))
    if im_l is None or im_r is None:
        return
    h = max(im_l.shape[0], im_r.shape[0])
    if im_l.shape[0] != h:
        im_l = cv2.resize(im_l, (int(im_l.shape[1] * h / im_l.shape[0]), h))
    if im_r.shape[0] != h:
        im_r = cv2.resize(im_r, (int(im_r.shape[1] * h / im_r.shape[0]), h))

    banner_h = 42
    gap = 8
    total_w = im_l.shape[1] + gap + im_r.shape[1]
    canvas = np.full((h + banner_h, total_w, 3), 24, dtype=np.uint8)
    canvas[banner_h : banner_h + h, : im_l.shape[1]] = im_l
    canvas[banner_h : banner_h + h, im_l.shape[1] + gap :] = im_r

    cv2.putText(canvas, title_left, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(
        canvas,
        title_right,
        (im_l.shape[1] + gap + 12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (100, 255, 160),
        2,
        cv2.LINE_AA,
    )
    out_img.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_img), canvas)


def run_visual_comparison(prod_model: YOLO, new_model: YOLO, rep_items: list[dict]) -> list[dict]:
    vis_dir = OUT_DIR / "visual_predictions"
    prod_dir = vis_dir / "prod"
    new_dir = vis_dir / "new"
    sbs_dir = vis_dir / "side_by_side"
    prod_dir.mkdir(parents=True, exist_ok=True)
    new_dir.mkdir(parents=True, exist_ok=True)
    sbs_dir.mkdir(parents=True, exist_ok=True)

    records = []
    for item in rep_items:
        img_path = item["image"]
        p_res = prod_model.predict(
            source=str(img_path), imgsz=640, conf=0.25, iou=0.7, device=0, save=True, project=str(vis_dir), name="prod", exist_ok=True, verbose=False
        )[0]
        n_res = new_model.predict(
            source=str(img_path), imgsz=640, conf=0.25, iou=0.7, device=0, save=True, project=str(vis_dir), name="new", exist_ok=True, verbose=False
        )[0]

        def parse_dets(r0, names):
            out = []
            if r0.boxes is not None:
                for b in r0.boxes:
                    cid = int(b.cls[0].item())
                    out.append({"class_name": names[cid], "confidence": round(float(b.conf[0].item()), 4)})
            return out

        prod_saved = prod_dir / img_path.name
        new_saved = new_dir / img_path.name
        sbs_saved = sbs_dir / img_path.name
        save_side_by_side(
            prod_saved,
            new_saved,
            sbs_saved,
            f"Production (phase5) | {img_path.name}",
            f"CarDD-4000 New | GT: {', '.join(item['gt_classes'])}",
        )

        records.append(
            {
                "filename": img_path.name,
                "target_class": item["target_class"],
                "gt_classes": item["gt_classes"],
                "prod_detections": parse_dets(p_res, prod_model.names),
                "new_detections": parse_dets(n_res, new_model.names),
                "side_by_side_path": str(sbs_saved),
            }
        )
    return records


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    if not torch.cuda.is_available():
        print("FATAL: CUDA not available.")
        return 1

    prod_sha_before = sha256_file(PROD_PT)
    new_sha_before = sha256_file(NEW_PT)

    prod_model = YOLO(str(PROD_PT))
    new_model = YOLO(str(NEW_PT))

    assert prod_model.task == "detect" and new_model.task == "detect", "Task mismatch"
    assert prod_model.names == new_model.names, f"Class mapping mismatch: {prod_model.names} vs {new_model.names}"

    prod_ckpt = torch.load(str(PROD_PT), map_location="cpu", weights_only=False)
    new_ckpt = torch.load(str(NEW_PT), map_location="cpu", weights_only=False)

    print("Both checkpoints verified cleanly with identical class mapping:", prod_model.names)

    # Identical test-set evaluation
    print("\n[1/4] Evaluating Production model (models/phase5/best.pt) on CarDD_4000 test split...")
    prod_val_obj = prod_model.val(data=str(DATA_YAML), project=str(OUT_DIR), name="prod_eval", exist_ok=True, **EVAL_PARAMS)
    prod_metrics = extract_metrics(prod_val_obj)

    print("\n[2/4] Evaluating New CarDD-4000 model on CarDD_4000 test split...")
    new_val_obj = new_model.val(data=str(DATA_YAML), project=str(OUT_DIR), name="new_eval", exist_ok=True, **EVAL_PARAMS)
    new_metrics = extract_metrics(new_val_obj)

    # Reload fresh un-fused / clean models for batch=1 latency benchmark
    test_images = sorted(TEST_IMAGES_DIR.glob("*.*"))
    print(f"\n[3/4] Running batch=1 latency & throughput benchmark across {len(test_images)} test images...")
    prod_lat = benchmark_single_image_latency(YOLO(str(PROD_PT)), test_images)
    new_lat = benchmark_single_image_latency(YOLO(str(NEW_PT)), test_images)

    # Representative visual predictions
    print("\n[4/4] Generating side-by-side visual predictions on representative test images...")
    rep_items = select_representative_test_images(max_per_class=2)
    vis_records = run_visual_comparison(YOLO(str(PROD_PT)), YOLO(str(NEW_PT)), rep_items)

    # Compute exact deltas (New - Prod)
    overall_delta = {
        k: round(new_metrics["overall"][k] - prod_metrics["overall"][k], 5)
        for k in ["precision", "recall", "mAP50", "mAP50_95"]
    }
    per_class_delta = {}
    for cname in prod_model.names.values():
        pm = prod_metrics["per_class"][cname]
        nm = new_metrics["per_class"][cname]
        per_class_delta[cname] = {
            "precision_delta": round(nm["precision"] - pm["precision"], 5),
            "recall_delta": round(nm["recall"] - pm["recall"], 5),
            "ap50_delta": round(nm["ap50"] - pm["ap50"], 5),
            "ap50_95_delta": round(nm["ap50_95"] - pm["ap50_95"], 5),
            "winner_ap50": "CarDD-4000 New" if nm["ap50"] > pm["ap50"] else ("Production" if pm["ap50"] > nm["ap50"] else "Tie"),
            "winner_ap50_95": "CarDD-4000 New" if nm["ap50_95"] > pm["ap50_95"] else ("Production" if pm["ap50_95"] > nm["ap50_95"] else "Tie"),
        }

    prod_sha_after = sha256_file(PROD_PT)
    new_sha_after = sha256_file(NEW_PT)

    results = {
        "hardware": {
            "gpu": torch.cuda.get_device_name(0),
            "pytorch": torch.__version__,
        },
        "evaluation_params": EVAL_PARAMS,
        "checkpoints": {
            "production": {
                "path": str(PROD_PT),
                "size_bytes": PROD_PT.stat().st_size,
                "sha256_before": prod_sha_before,
                "sha256_after": prod_sha_after,
                "untouched": prod_sha_before == prod_sha_after,
                "classes": prod_model.names,
                "ckpt_train_args_imgsz": (prod_ckpt.get("train_args") or {}).get("imgsz"),
            },
            "new_cardd4000": {
                "path": str(NEW_PT),
                "size_bytes": NEW_PT.stat().st_size,
                "sha256_before": new_sha_before,
                "sha256_after": new_sha_after,
                "untouched": new_sha_before == new_sha_after,
                "classes": new_model.names,
                "ckpt_train_args_imgsz": (new_ckpt.get("train_args") or {}).get("imgsz"),
            },
        },
        "production_test_eval": prod_metrics,
        "new_test_eval": new_metrics,
        "overall_delta_new_minus_prod": overall_delta,
        "per_class_delta_new_minus_prod": per_class_delta,
        "latency_benchmark_batch1": {
            "production": prod_lat,
            "new_cardd4000": new_lat,
        },
        "visual_comparison": vis_records,
    }

    out_json = OUT_DIR / "benchmark_results.json"
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nBenchmark complete! Saved JSON to {out_json}")
    print("Overall Production:", json.dumps(prod_metrics["overall"]))
    print("Overall New       :", json.dumps(new_metrics["overall"]))
    print("Overall Delta     :", json.dumps(overall_delta))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
