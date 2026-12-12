import os
import sys
import time
import hashlib
import torch
from ultralytics import YOLO

PROD_BASELINE = "models/phase5/best.pt"
EXPECTED_PROD_SHA = "90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565"

EXP_ROOT = "runs/phase9_19/checkpoints"
DATASET_EXPANDED = "datasets/CarDD_Expanded_v1/dataset.yaml"
DATASET_SEG = "runs/phase9_19/datasets/cardd_seg/dataset.yaml"

def compute_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def verify_prod_invariant():
    actual = compute_sha256(PROD_BASELINE)
    assert actual == EXPECTED_PROD_SHA, f"CRITICAL SAFETY VIOLATION: Production model altered! {actual}"
    print(f"[SAFETY GUARANTEE] Production model invariant verified: {actual}")

def run_training_experiment(name, model_init, dataset_yaml, imgsz=640, epochs=25, batch=16, extra_args=None):
    print(f"\n=======================================================")
    print(f"Starting Phase 9.19 Experiment: {name}")
    print(f"Model: {model_init}, Dataset: {dataset_yaml}, imgsz={imgsz}, epochs={epochs}, batch={batch}")
    print(f"=======================================================\n")
    
    verify_prod_invariant()
    torch.cuda.empty_cache()
    
    save_dir = os.path.join(EXP_ROOT, name)
    os.makedirs(save_dir, exist_ok=True)
    
    model = YOLO(model_init)
    
    train_args = {
        "data": dataset_yaml,
        "epochs": epochs,
        "imgsz": imgsz,
        "batch": batch,
        "device": 0,
        "seed": 42,
        "deterministic": True,
        "project": EXP_ROOT,
        "name": name,
        "exist_ok": True,
        "plots": True,
        "save": True,
        "verbose": False
    }
    if extra_args:
        train_args.update(extra_args)
        
    start_time = time.time()
    results = model.train(**train_args)
    duration = time.time() - start_time
    peak_vram = torch.cuda.max_memory_allocated(0) / (1024**2)
    
    best_pt = os.path.join(save_dir, "weights", "best.pt")
    assert os.path.exists(best_pt), f"best.pt not found at {best_pt}"
    best_sha = compute_sha256(best_pt)
    print(f"[SUCCESS] {name} completed in {duration:.2f}s (Peak VRAM: {peak_vram:.1f}MB)")
    print(f"Candidate best.pt: {best_pt} (SHA-256: {best_sha})")
    
    verify_prod_invariant()
    return best_pt, duration, peak_vram, best_sha

if __name__ == "__main__":
    verify_prod_invariant()
    os.makedirs(EXP_ROOT, exist_ok=True)
    
    results = {}
    
    # Track 1: P919-EXP01 YOLOv8-seg Instance Segmentation
    p1, d1, v1, s1 = run_training_experiment(
        "P919_EXP01_yolov8_seg",
        model_init="yolov8n-seg.pt",
        dataset_yaml=DATASET_SEG,
        imgsz=640,
        epochs=25,
        batch=16
    )
    results["P919-EXP01"] = {"path": p1, "duration": d1, "vram": v1, "sha256": s1}
    
    # Track 3: P919-EXP03 High-Resolution Native Detection (800px)
    p3, d3, v3, s3 = run_training_experiment(
        "P919_EXP03_hires_800",
        model_init="yolov8n.pt",
        dataset_yaml=DATASET_EXPANDED,
        imgsz=800,
        epochs=25,
        batch=8
    )
    results["P919-EXP03"] = {"path": p3, "duration": d3, "vram": v3, "sha256": s3}
    
    # Track 4: P919-EXP04 P2 Small-Object Architecture (Stride 4 head)
    p4, d4, v4, s4 = run_training_experiment(
        "P919_EXP04_p2_architecture",
        model_init="yolov8n-p2.yaml",
        dataset_yaml=DATASET_EXPANDED,
        imgsz=640,
        epochs=25,
        batch=8
    )
    results["P919-EXP04"] = {"path": p4, "duration": d4, "vram": v4, "sha256": s4}
    
    # Track 5: P919-EXP05 Class-Balanced Loss Optimization
    p5, d5, v5, s5 = run_training_experiment(
        "P919_EXP05_balanced_loss",
        model_init="yolov8n.pt",
        dataset_yaml=DATASET_EXPANDED,
        imgsz=640,
        epochs=25,
        batch=16,
        extra_args={"box": 7.5, "cls": 1.5, "dfl": 1.5, "close_mosaic": 10}
    )
    results["P919-EXP05"] = {"path": p5, "duration": d5, "vram": v5, "sha256": s5}
    
    # Track 6: P919-EXP06 Best Justified Combined Approach (High-Res 800 + Balanced Loss)
    p6, d6, v6, s6 = run_training_experiment(
        "P919_EXP06_combined",
        model_init="yolov8n.pt",
        dataset_yaml=DATASET_EXPANDED,
        imgsz=800,
        epochs=25,
        batch=8,
        extra_args={"box": 8.0, "cls": 1.5, "dfl": 1.5, "close_mosaic": 10}
    )
    results["P919-EXP06"] = {"path": p6, "duration": d6, "vram": v6, "sha256": s6}
    
    print("\n=======================================================")
    print("All Phase 9.19 Training Experiments Completed Successfully!")
    print("=======================================================")
    for k, v in results.items():
        print(f"{k}: {v['path']} (Duration: {v['duration']:.1f}s, VRAM: {v['vram']:.1f}MB, SHA-256: {v['sha256'][:16]}...)")
