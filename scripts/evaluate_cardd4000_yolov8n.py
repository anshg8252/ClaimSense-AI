"""ClaimSense AI - CarDD-4000 YOLOv8n Evaluation & Sample Inference Script.

Evaluates the selected best checkpoint from runs/cardd4000/yolov8n_full/weights/best.pt:
  1. Verifies checkpoint loadability, metadata, and SHA-256 hash.
  2. Runs validation-set evaluation (split='val') -> runs/cardd4000/yolov8n_full/eval_val/.
  3. Runs ONE final evaluation on the untouched test set (split='test') -> runs/cardd4000/yolov8n_full/eval_test/.
  4. Runs inference on representative CarDD test images covering all 6 classes -> runs/cardd4000/yolov8n_full/sample_predictions/.
  5. Writes evaluation_report.json and verifies production model isolation.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import torch
from ultralytics import YOLO

WORKTREE_ROOT = Path(__file__).resolve().parent.parent
RUN_DIR = WORKTREE_ROOT / "runs" / "cardd4000" / "yolov8n_full"
BEST_PT = RUN_DIR / "weights" / "best.pt"
DATA_YAML = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml")
TEST_IMAGES_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\images")
TEST_LABELS_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\labels")
PROD_MODEL = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt")


def sha256_file(path: Path) -> str | None:
    if not path.exists():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def extract_val_metrics(metrics_obj) -> dict:
    """Extract overall, per-class, speed, and confusion matrix from Ultralytics DetMetrics."""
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

    cm_matrix = None
    if getattr(metrics_obj, "confusion_matrix", None) is not None:
        cm_matrix = metrics_obj.confusion_matrix.matrix.tolist()

    return {
        "overall": {
            "precision": round(float(box.mp), 5),
            "recall": round(float(box.mr), 5),
            "mAP50": round(float(box.map50), 5),
            "mAP50_95": round(float(box.map), 5),
            "fitness": round(float(metrics_obj.fitness), 5),
        },
        "per_class": per_class,
        "speed_ms_per_img": {k: round(float(v), 3) for k, v in metrics_obj.speed.items()},
        "confusion_matrix_labels": [names[i] for i in sorted(names.keys())] + ["background"],
        "confusion_matrix": cm_matrix,
    }


def select_representative_test_images(max_per_class: int = 2) -> list[dict]:
    """Select test images covering all 6 damage classes (preferring clear/diverse examples)."""
    selected = []
    seen_files = set()
    class_names = {
        0: "dent",
        1: "scratch",
        2: "crack",
        3: "glass shatter",
        4: "lamp broken",
        5: "tire flat",
    }

    # Build map of class_id -> list of (img_path, classes_in_img)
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

    # Pick rarest classes first so every class is well represented
    for cid in [5, 3, 4, 2, 0, 1]:
        picked = 0
        for img_path, cids in by_class[cid]:
            if img_path.name in seen_files:
                continue
            seen_files.add(img_path.name)
            selected.append(
                {
                    "image": img_path,
                    "target_class_id": cid,
                    "target_class_name": class_names[cid],
                    "gt_classes": [class_names[c] for c in cids],
                }
            )
            picked += 1
            if picked >= max_per_class:
                break
    return selected


def main() -> int:
    if not BEST_PT.exists():
        print(f"FATAL: best.pt not found at {BEST_PT}")
        return 1

    prod_before = sha256_file(PROD_MODEL)
    best_sha256 = sha256_file(BEST_PT)

    # 1. Load checkpoint metadata & verify Ultralytics model load
    ckpt = torch.load(str(BEST_PT), map_location="cpu", weights_only=False)
    ckpt_epoch = ckpt.get("epoch")
    ckpt_best_fitness = ckpt.get("best_fitness")
    print(f"Loaded best.pt: SHA256={best_sha256}")
    print(f"Checkpoint metadata: epoch={ckpt_epoch}, best_fitness={ckpt_best_fitness}")

    model = YOLO(str(BEST_PT))
    print(f"Ultralytics model loaded cleanly. Task={model.task}, Classes={model.names}")

    # 2. Validation set evaluation
    print("\n=== Evaluating best.pt on VALIDATION set ===")
    val_metrics = model.val(
        data=str(DATA_YAML),
        split="val",
        imgsz=640,
        batch=4,
        workers=2,
        device=0,
        plots=True,
        project=str(RUN_DIR),
        name="eval_val",
        exist_ok=True,
    )
    val_summary = extract_val_metrics(val_metrics)
    print("Validation overall:", json.dumps(val_summary["overall"], indent=2))

    # 3. Untouched Test set evaluation (single final evaluation)
    print("\n=== Evaluating best.pt on UNTOUCHED TEST set ===")
    test_metrics = model.val(
        data=str(DATA_YAML),
        split="test",
        imgsz=640,
        batch=4,
        workers=2,
        device=0,
        plots=True,
        project=str(RUN_DIR),
        name="eval_test",
        exist_ok=True,
    )
    test_summary = extract_val_metrics(test_metrics)
    print("Test overall:", json.dumps(test_summary["overall"], indent=2))

    # 4. Representative test inference
    print("\n=== Running representative inference on CarDD test images ===")
    rep_items = select_representative_test_images(max_per_class=2)
    sample_pred_dir = RUN_DIR / "sample_predictions"
    sample_pred_dir.mkdir(parents=True, exist_ok=True)
    inference_outputs = []

    for item in rep_items:
        img_path = item["image"]
        res = model.predict(
            source=str(img_path),
            imgsz=640,
            conf=0.25,
            device=0,
            save=True,
            project=str(RUN_DIR),
            name="sample_predictions",
            exist_ok=True,
            verbose=False,
        )
        r0 = res[0]
        dets = []
        if r0.boxes is not None:
            for b in r0.boxes:
                cid = int(b.cls[0].item())
                dets.append(
                    {
                        "class_id": cid,
                        "class_name": model.names[cid],
                        "confidence": round(float(b.conf[0].item()), 4),
                        "xyxy": [round(float(x), 1) for x in b.xyxy[0].tolist()],
                    }
                )
        inference_outputs.append(
            {
                "filename": img_path.name,
                "saved_plot": str(sample_pred_dir / img_path.name),
                "target_class": item["target_class_name"],
                "gt_classes": item["gt_classes"],
                "num_detections": len(dets),
                "detections": dets,
                "speed_ms": {k: round(float(v), 3) for k, v in r0.speed.items()},
            }
        )

    prod_after = sha256_file(PROD_MODEL)

    report = {
        "checkpoint": {
            "path": str(BEST_PT),
            "size_bytes": BEST_PT.stat().st_size,
            "sha256": best_sha256,
            "ckpt_epoch_field": ckpt_epoch,
            "ckpt_best_fitness": float(ckpt_best_fitness) if ckpt_best_fitness is not None else None,
            "classes": model.names,
        },
        "validation_eval": val_summary,
        "test_eval": test_summary,
        "sample_inference": inference_outputs,
        "production_isolation": {
            "prod_model": str(PROD_MODEL),
            "hash_before": prod_before,
            "hash_after": prod_after,
            "untouched": prod_before == prod_after,
        },
    }

    report_path = RUN_DIR / "evaluation_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nEvaluation report saved to: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
