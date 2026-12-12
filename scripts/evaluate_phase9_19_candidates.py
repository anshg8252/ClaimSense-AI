import os
import glob
import json
import time
import hashlib
import csv
from collections import defaultdict
import numpy as np
import torch
from PIL import Image
from ultralytics import YOLO

CLASSES = ["dent", "scratch", "crack", "glass shatter", "lamp broken", "tire flat"]

def compute_sha256(path):
    if not os.path.exists(path):
        return "N/A"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def box_iou(b1, b2):
    # b: [x1, y1, x2, y2] normalized
    xA = max(b1[0], b2[0])
    yA = max(b1[1], b2[1])
    xB = min(b1[2], b2[2])
    yB = min(b1[3], b2[3])
    inter = max(0.0, xB - xA) * max(0.0, yB - yA)
    area1 = (b1[2] - b1[0]) * (b1[3] - b1[1])
    area2 = (b2[2] - b2[0]) * (b2[3] - b2[1])
    union = area1 + area2 - inter
    return inter / union if union > 0 else 0.0

def load_ground_truth(lbl_dir):
    gt = {}
    lbl_files = glob.glob(os.path.join(lbl_dir, "*.txt"))
    for lf in lbl_files:
        stem = os.path.splitext(os.path.basename(lf))[0]
        boxes = []
        with open(lf, "r") as f:
            for line in f:
                parts = line.strip().split()
                if not parts:
                    continue
                c = int(parts[0])
                if len(parts) == 5:
                    cx, cy, w, h = map(float, parts[1:5])
                    x1, y1, x2, y2 = cx - w/2, cy - h/2, cx + w/2, cy + h/2
                    boxes.append({"cls": c, "box": [x1, y1, x2, y2], "area": w*h})
                elif len(parts) > 5:
                    # Polygon in YOLO format
                    coords = list(map(float, parts[1:]))
                    xs = coords[0::2]
                    ys = coords[1::2]
                    x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
                    boxes.append({"cls": c, "box": [x1, y1, x2, y2], "area": (x2-x1)*(y2-y1)})
        gt[stem] = boxes
    return gt

def compute_metrics_at_tau(all_preds, gt_data, tau=0.25, iou_thresh=0.40):
    cls_tp = defaultdict(int)
    cls_fp = defaultdict(int)
    cls_fn = defaultdict(int)
    cls_gt = defaultdict(int)

    for stem, gt_boxes in gt_data.items():
        preds = [p for p in all_preds.get(stem, []) if p["conf"] >= tau]
        preds = sorted(preds, key=lambda x: x["conf"], reverse=True)

        matched_gt = set()
        for p in preds:
            best_iou = 0.0
            best_idx = -1
            for g_idx, g in enumerate(gt_boxes):
                if g_idx in matched_gt or g["cls"] != p["cls"]:
                    continue
                iou = box_iou(p["box"], g["box"])
                if iou > best_iou:
                    best_iou = iou
                    best_idx = g_idx
            if best_iou >= iou_thresh and best_idx != -1:
                cls_tp[p["cls"]] += 1
                matched_gt.add(best_idx)
            else:
                cls_fp[p["cls"]] += 1

        for g_idx, g in enumerate(gt_boxes):
            cls_gt[g["cls"]] += 1
            if g_idx not in matched_gt:
                cls_fn[g["cls"]] += 1

    total_tp = sum(cls_tp.values())
    total_fp = sum(cls_fp.values())
    total_fn = sum(cls_fn.values())
    total_gt = sum(cls_gt.values())

    precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) > 0 else 0.0
    recall = total_tp / total_gt if total_gt > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    per_class = {}
    for c_idx, c_name in enumerate(CLASSES):
        tp = cls_tp[c_idx]
        fp = cls_fp[c_idx]
        fn = cls_fn[c_idx]
        gt = cls_gt[c_idx]
        p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        r = tp / gt if gt > 0 else 0.0
        f = 2 * p * r / (p + r) if (p + r) > 0 else 0.0
        per_class[c_name] = {
            "gt": gt, "tp": tp, "fp": fp, "fn": fn,
            "precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4)
        }

    return {
        "tau": tau,
        "total_gt": total_gt,
        "tp": total_tp,
        "fp": total_fp,
        "fn": total_fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "per_class": per_class
    }

def evaluate_standard_model(name, weight_path, img_dir, lbl_dir, data_yaml=None, is_seg=False):
    print(f"\n========================================================")
    print(f"Evaluating {name} ({weight_path})")
    print(f"========================================================")
    gt_data = load_ground_truth(lbl_dir)
    img_files = sorted(glob.glob(os.path.join(img_dir, "*.*")))
    sha256_hash = compute_sha256(weight_path)
    model = YOLO(weight_path)

    # 1. Official COCO validator metrics
    val_metrics = {"map50": 0.0, "map50_95": 0.0, "class_map50": {}}
    if data_yaml and os.path.exists(data_yaml):
        try:
            val_res = model.val(data=data_yaml, split="val" if "val" in img_dir else "test", device=0, verbose=False, plots=False)
            val_metrics["map50"] = float(val_res.box.map50)
            val_metrics["map50_95"] = float(val_res.box.map)
            if hasattr(val_res.box, "maps") and len(val_res.box.maps) == len(CLASSES):
                val_metrics["class_map50"] = {CLASSES[i]: round(float(val_res.box.maps[i]), 4) for i in range(len(CLASSES))}
        except Exception as e:
            print(f"Validator val() warning: {e}")

    # 2. Warmup
    for _ in range(5):
        _ = model.predict(img_files[0], conf=0.01, device=0, verbose=False)

    # 3. Collect predictions & measure latency
    latencies = []
    all_preds = {}
    for ip in img_files:
        stem = os.path.splitext(os.path.basename(ip))[0]
        t0 = time.perf_counter()
        preds = model.predict(ip, conf=0.01, device=0, verbose=False)[0]
        latencies.append((time.perf_counter() - t0) * 1000.0)

        boxes = []
        if preds.boxes is not None and len(preds.boxes) > 0:
            for b in preds.boxes:
                c = int(b.cls[0].item())
                cf = float(b.conf[0].item())
                xyxyn = b.xyxyn[0].tolist()
                boxes.append({"cls": c, "conf": cf, "box": xyxyn})
        all_preds[stem] = boxes

    avg_latency = float(np.mean(latencies))

    # 4. Multi-threshold sweep
    sweep = {}
    for tau in [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50]:
        sweep[f"tau_{tau:.2f}"] = compute_metrics_at_tau(all_preds, gt_data, tau=tau)

    m025 = sweep["tau_0.25"]
    m010 = sweep["tau_0.10"]
    print(f"Operational @ tau=0.25: Precision={m025['precision']}, Recall={m025['recall']}, F1={m025['f1']}, Latency={avg_latency:.2f}ms")
    print(f"  Dent Recall: {m025['per_class']['dent']['recall']} ({m025['per_class']['dent']['tp']}/{m025['per_class']['dent']['gt']})")
    print(f"  Crack Recall: {m025['per_class']['crack']['recall']} ({m025['per_class']['crack']['tp']}/{m025['per_class']['crack']['gt']}) [tau=0.10: {m010['per_class']['crack']['recall']}]")
    print(f"  Scratch Recall: {m025['per_class']['scratch']['recall']} ({m025['per_class']['scratch']['tp']}/{m025['per_class']['scratch']['gt']}) [tau=0.10: {m010['per_class']['scratch']['recall']}]")

    return {
        "model_name": name,
        "weight_path": weight_path,
        "sha256": sha256_hash,
        "map50": round(val_metrics["map50"], 4),
        "map50_95": round(val_metrics["map50_95"], 4),
        "class_map50": val_metrics["class_map50"],
        "avg_latency_ms": round(avg_latency, 2),
        "op_tau_025": m025,
        "op_tau_010": m010,
        "sweep": sweep
    }

def evaluate_sahi_model(name, weight_path, img_dir, lbl_dir):
    print(f"\n========================================================")
    print(f"Evaluating SAHI Sliced Inference for {name}")
    print(f"========================================================")
    from sahi import AutoDetectionModel
    from sahi.predict import get_sliced_prediction

    gt_data = load_ground_truth(lbl_dir)
    img_files = sorted(glob.glob(os.path.join(img_dir, "*.*")))
    sha256_hash = compute_sha256(weight_path)

    detection_model = AutoDetectionModel.from_pretrained(
        model_type="yolov8",
        model_path=weight_path,
        confidence_threshold=0.01,
        device="cuda:0"
    )

    # Warmup
    _ = get_sliced_prediction(img_files[0], detection_model, slice_height=320, slice_width=320,
                              overlap_height_ratio=0.25, overlap_width_ratio=0.25, verbose=0)

    latencies = []
    all_preds = {}
    for ip in img_files:
        stem = os.path.splitext(os.path.basename(ip))[0]
        with Image.open(ip) as im:
            w_img, h_img = im.size

        t0 = time.perf_counter()
        sahi_res = get_sliced_prediction(
            ip,
            detection_model,
            slice_height=320,
            slice_width=320,
            overlap_height_ratio=0.25,
            overlap_width_ratio=0.25,
            verbose=0
        )
        latencies.append((time.perf_counter() - t0) * 1000.0)

        boxes = []
        for obj in sahi_res.object_prediction_list:
            c = obj.category.id
            cf = obj.score.value
            b = obj.bbox
            xyxyn = [b.minx / w_img, b.miny / h_img, b.maxx / w_img, b.maxy / h_img]
            boxes.append({"cls": c, "conf": cf, "box": xyxyn})
        all_preds[stem] = boxes

    avg_latency = float(np.mean(latencies))

    sweep = {}
    for tau in [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50]:
        sweep[f"tau_{tau:.2f}"] = compute_metrics_at_tau(all_preds, gt_data, tau=tau)

    m025 = sweep["tau_0.25"]
    m010 = sweep["tau_0.10"]
    print(f"Operational @ tau=0.25: Precision={m025['precision']}, Recall={m025['recall']}, F1={m025['f1']}, Latency={avg_latency:.2f}ms")
    print(f"  Dent Recall: {m025['per_class']['dent']['recall']} ({m025['per_class']['dent']['tp']}/{m025['per_class']['dent']['gt']})")
    print(f"  Crack Recall: {m025['per_class']['crack']['recall']} ({m025['per_class']['crack']['tp']}/{m025['per_class']['crack']['gt']}) [tau=0.10: {m010['per_class']['crack']['recall']}]")
    print(f"  Scratch Recall: {m025['per_class']['scratch']['recall']} ({m025['per_class']['scratch']['tp']}/{m025['per_class']['scratch']['gt']}) [tau=0.10: {m010['per_class']['scratch']['recall']}]")

    return {
        "model_name": name,
        "weight_path": weight_path,
        "sha256": sha256_hash,
        "map50": 0.0,
        "map50_95": 0.0,
        "class_map50": {},
        "avg_latency_ms": round(avg_latency, 2),
        "op_tau_025": m025,
        "op_tau_010": m010,
        "sweep": sweep
    }

def main():
    val_img_dir = "datasets/CarDD_Expanded_v1/val/images"
    val_lbl_dir = "datasets/CarDD_Expanded_v1/val/labels"
    test_img_dir = "datasets/CarDD_300/test/images"
    test_lbl_dir = "datasets/CarDD_300/test/labels"
    data_yaml = "datasets/CarDD_Expanded_v1/dataset.yaml"
    seg_yaml = "runs/phase9_19/datasets/cardd_seg/dataset.yaml"

    os.makedirs("runs/phase9_19/evaluations", exist_ok=True)
    os.makedirs("runs/phase9_19/reports", exist_ok=True)

    candidates = [
        ("Phase 5 Baseline (Production)", "models/phase5/best.pt", data_yaml, False),
        ("P919-EXP01 YOLOv8-Seg", "runs/phase9_19/checkpoints/P919_EXP01_yolov8_seg/weights/best.pt", seg_yaml, True),
        ("P919-EXP03 HiRes 800", "runs/phase9_19/checkpoints/P919_EXP03_hires_800/weights/best.pt", data_yaml, False),
        ("P919-EXP04 P2 Architecture", "runs/phase9_19/checkpoints/P919_EXP04_p2_architecture/weights/best.pt", data_yaml, False),
        ("P919-EXP05 Balanced Loss", "runs/phase9_19/checkpoints/P919_EXP05_balanced_loss/weights/best.pt", data_yaml, False),
        ("P919-EXP06 Combined HiRes+Loss", "runs/phase9_19/checkpoints/P919_EXP06_combined/weights/best.pt", data_yaml, False),
    ]

    print("\n========================================================")
    print("STAGE 1: VALIDATION SPLIT EVALUATION (45 images)")
    print("========================================================")
    val_results = {}
    for name, path, yaml_p, is_seg in candidates:
        if os.path.exists(path):
            val_results[name] = evaluate_standard_model(name, path, val_img_dir, val_lbl_dir, data_yaml=yaml_p, is_seg=is_seg)

    # Evaluate SAHI on P919-EXP05 on validation split
    best_cand_weight = "runs/phase9_19/checkpoints/P919_EXP05_balanced_loss/weights/best.pt"
    if os.path.exists(best_cand_weight):
        val_results["P919-EXP02 SAHI (on EXP05)"] = evaluate_sahi_model("P919-EXP02 SAHI (on EXP05)", best_cand_weight, val_img_dir, val_lbl_dir)

    val_out_path = "runs/phase9_19/evaluations/val_evaluation_results.json"
    with open(val_out_path, "w") as f:
        json.dump(val_results, f, indent=2)
    print(f"\n[OK] Validation results saved to {val_out_path}")

    # Summary table on validation
    print("\n--- VALIDATION SPLIT SUMMARY (@ tau=0.25) ---")
    print(f"{'Model':<32} | {'mAP50':<7} | {'Prec':<7} | {'Rec':<7} | {'F1':<7} | {'Dent R':<7} | {'Crack R':<8} | {'Scrat R':<8} | {'Lat(ms)':<8}")
    print("-" * 105)
    for name, r in val_results.items():
        m = r["op_tau_025"]
        pc = m["per_class"]
        print(f"{name:<32} | {r['map50']:<7.4f} | {m['precision']:<7.4f} | {m['recall']:<7.4f} | {m['f1']:<7.4f} | {pc['dent']['recall']:<7.4f} | {pc['crack']['recall']:<8.4f} | {pc['scratch']['recall']:<8.4f} | {r['avg_latency_ms']:<8.1f}")

    print("\n========================================================")
    print("STAGE 2: HELD-OUT TEST SPLIT EVALUATION (45 images)")
    print("========================================================")
    test_results = {}
    # Evaluate Baseline + All Key Phase 9.19 Candidates on Frozen Test Split for complete comparison
    test_candidates = [
        ("Phase 5 Baseline (Production)", "models/phase5/best.pt", data_yaml, False),
        ("P919-EXP01 YOLOv8-Seg", "runs/phase9_19/checkpoints/P919_EXP01_yolov8_seg/weights/best.pt", seg_yaml, True),
        ("P919-EXP03 HiRes 800", "runs/phase9_19/checkpoints/P919_EXP03_hires_800/weights/best.pt", data_yaml, False),
        ("P919-EXP05 Balanced Loss", "runs/phase9_19/checkpoints/P919_EXP05_balanced_loss/weights/best.pt", data_yaml, False),
        ("P919-EXP06 Combined HiRes+Loss", "runs/phase9_19/checkpoints/P919_EXP06_combined/weights/best.pt", data_yaml, False),
    ]

    for name, path, yaml_p, is_seg in test_candidates:
        if os.path.exists(path):
            test_results[name] = evaluate_standard_model(name, path, test_img_dir, test_lbl_dir, data_yaml=yaml_p, is_seg=is_seg)

    # SAHI on Test split
    if os.path.exists(best_cand_weight):
        test_results["P919-EXP02 SAHI (on EXP05)"] = evaluate_sahi_model("P919-EXP02 SAHI (on EXP05)", best_cand_weight, test_img_dir, test_lbl_dir)

    test_out_path = "runs/phase9_19/evaluations/test_evaluation_results.json"
    with open(test_out_path, "w") as f:
        json.dump(test_results, f, indent=2)
    print(f"\n[OK] Test results saved to {test_out_path}")

    # Save per_class_evaluation.json in reports
    per_class_report = "runs/phase9_19/reports/per_class_evaluation.json"
    with open(per_class_report, "w") as f:
        json.dump(test_results, f, indent=2)
    print(f"[OK] Per-class report saved to {per_class_report}")

    print("\n--- HELD-OUT TEST SPLIT SUMMARY (@ tau=0.25) ---")
    print(f"{'Model':<32} | {'mAP50':<7} | {'Prec':<7} | {'Rec':<7} | {'F1':<7} | {'Dent R':<7} | {'Crack R':<8} | {'Scrat R':<8} | {'Lat(ms)':<8}")
    print("-" * 105)
    for name, r in test_results.items():
        m = r["op_tau_025"]
        pc = m["per_class"]
        print(f"{name:<32} | {r['map50']:<7.4f} | {m['precision']:<7.4f} | {m['recall']:<7.4f} | {m['f1']:<7.4f} | {pc['dent']['recall']:<7.4f} | {pc['crack']['recall']:<8.4f} | {pc['scratch']['recall']:<8.4f} | {r['avg_latency_ms']:<8.1f}")

    print("\n--- HELD-OUT TEST SPLIT SUMMARY (@ tau=0.10 calibrated) ---")
    print(f"{'Model':<32} | {'Prec':<7} | {'Rec':<7} | {'F1':<7} | {'Dent R':<7} | {'Crack R':<8} | {'Scrat R':<8} | {'Total FP':<8}")
    print("-" * 95)
    for name, r in test_results.items():
        m = r["op_tau_010"]
        pc = m["per_class"]
        print(f"{name:<32} | {m['precision']:<7.4f} | {m['recall']:<7.4f} | {m['f1']:<7.4f} | {pc['dent']['recall']:<7.4f} | {pc['crack']['recall']:<8.4f} | {pc['scratch']['recall']:<8.4f} | {m['fp']:<8}")

if __name__ == "__main__":
    main()
