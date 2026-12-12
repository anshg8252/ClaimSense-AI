# Head-to-Head Benchmark Report: Production YOLOv8n (`phase5`) vs. CarDD-4000 YOLOv8n

**Date:** 2026-12-07  
**Benchmark Directory:** `runs/cardd4000/head_to_head_benchmark/`  
**Dataset:** `C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml` — untouched `test` split (**374 images**, **785 annotations**)  
**Hardware:** `NVIDIA GeForce RTX 3050 Laptop GPU` (4,096 MiB VRAM) | PyTorch `2.11.0+cu128` | Ultralytics `8.4.229`

---

## 1. Checkpoint Verification & Class Mapping

Both checkpoints loaded cleanly via Ultralytics (`task=detect`) and share the exact same 6-class mapping (`{0: 'dent', 1: 'scratch', 2: 'crack', 3: 'glass shatter', 4: 'lamp broken', 5: 'tire flat'}`). Both files remained **100% unmodified** before and after the benchmark.

| Property | Production (`models/phase5/best.pt`) | New (`runs/cardd4000/yolov8n_full/weights/best.pt`) |
|---|---|---|
| Path | `C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt` | `...\runs\cardd4000\yolov8n_full\weights\best.pt` |
| File Size | `6,472,234` bytes | `6,492,970` bytes |
| SHA-256 (verified before & after) | `90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565` | `b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e` |
| Class Count & Names | `6` (`dent`, `scratch`, `crack`, `glass shatter`, `lamp broken`, `tire flat`) | `6` (`dent`, `scratch`, `crack`, `glass shatter`, `lamp broken`, `tire flat`) |
| Training Origin (from checkpoint metadata) | `epochs=1`, `imgsz=416`, `batch=16`, `device='cpu'`, `CarDD_300` (`models/test_run/test_epoch`, `val/cls_loss=344.07`, `mAP50=0.00271`) | `epochs=100` (best at Epoch 80), `imgsz=640`, `batch=4`, `device=0` (CUDA), `CarDD_4000` |

> **Critical Diagnostic Finding:** Inspecting `models/phase5/best.pt` checkpoint metadata (`ckpt['train_args']` and `ckpt['train_results']`) revealed that the current `models/phase5/best.pt` file is actually an unconverged **1-epoch CPU test-run checkpoint** (`imgsz=416`, `CarDD_300`). As a result, its classification head is uncalibrated and outputs hundreds of false-positive detections per image.

---

## 2. Identical Evaluation Configuration

Both models were evaluated sequentially on GPU 0 using the exact same parameters (`scripts/benchmark_head_to_head.py`):
- `split="test"` (374 images, 785 ground-truth boxes)
- `imgsz=640`, `batch=4`, `workers=2`, `device=0`, `conf=0.001`, `iou=0.7`, `half=True`, `plots=True`

---

## 3. Overall Test-Set Metrics Comparison

| Metric | Production (`phase5`) | CarDD-4000 New | Absolute Delta (New − Prod) | Winner |
|---|---:|---:|---:|---|
| **Precision** | 0.00543 | **0.73413** | **+0.72870** | **CarDD-4000 New** |
| **Recall** | 0.21595 | **0.63872** | **+0.42277** | **CarDD-4000 New** |
| **mAP@50** | 0.00144 | **0.69093** | **+0.68949** | **CarDD-4000 New** |
| **mAP@50-95** | 0.00040 | **0.53637** | **+0.53597** | **CarDD-4000 New** |

**Overall Winner:** **CarDD-4000 New** by a decisive margin across all detection metrics (`+0.68949` mAP@50, `+0.53597` mAP@50-95).

---

## 4. Per-Class AP & Recall Comparison

| Class | Prod P | New P | Prod R | New R | Prod AP@50 | New AP@50 | Δ AP@50 | Prod AP@50-95 | New AP@50-95 | Δ AP@50-95 | Winner |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `dent` (0) | 0.00238 | **0.64206** | 0.30508 | **0.56356** | 0.00143 | **0.58136** | +0.57993 | 0.00038 | **0.31712** | +0.31674 | **CarDD-4000 New** |
| `scratch` (1) | 0.00000 | **0.63448** | 0.00000 | **0.47495** | 0.00000 | **0.53959** | +0.53959 | 0.00000 | **0.29187** | +0.29187 | **CarDD-4000 New** |
| `crack` (2) | 0.00000 | **0.48629** | 0.00000 | **0.25714** | 0.00000 | **0.33008** | +0.33008 | 0.00000 | **0.17230** | +0.17230 | **CarDD-4000 New** |
| `glass shatter` (3) | 0.00380 | **0.91356** | 0.90141 | **0.94366** | 0.00521 | **0.98028** | +0.97507 | 0.00167 | **0.91399** | +0.91232 | **CarDD-4000 New** |
| `lamp broken` (4) | 0.01181 | **0.79651** | 0.05797 | **0.73749** | 0.00120 | **0.81153** | +0.81033 | 0.00026 | **0.65570** | +0.65544 | **CarDD-4000 New** |
| `tire flat` (5) | 0.01457 | **0.93190** | 0.03125 | **0.85552** | 0.00079 | **0.90272** | +0.90193 | 0.00008 | **0.86725** | +0.86717 | **CarDD-4000 New** |

**Per-Class Winner:** **CarDD-4000 New wins 6 out of 6 classes** on Precision, Recall, AP@50, and AP@50-95.

---

## 5. Confusion Matrix Comparison

- **Production (`prod_eval/confusion_matrix_normalized.png`):**
  - Massive false-positive flooding (`62,162` background false positives classified as `dent`, `28,348` as `glass shatter`, `11,687` as `crack`, `8,340` as `lamp broken`), `0.00` true positives on `scratch` and `tire flat`, and high miss rates (`47%` `dent`, `54%` `scratch`, `76%` `crack` missed to background).
- **CarDD-4000 New (`new_eval/confusion_matrix_normalized.png`):**
  - Clean diagonal dominance: `glass shatter` (`99%`), `tire flat` (`94%`), `lamp broken` (`93%`), `scratch` (`85%`), `dent` (`83%`), `crack` (`77%`), with drastically lower false-positive rates and minimal miss rates (`0%` on `glass shatter`, `5%–10%` on other classes).

---

## 6. Inference Latency & Throughput Comparison (Same Hardware: RTX 3050 Laptop GPU)

### A. Single-Image Steady-State Benchmark (`batch=1`, 10-image warmup, all 374 test images at `imgsz=640, conf=0.25, iou=0.7, half=True`)

| Metric | Production (`phase5`) | CarDD-4000 New | Difference |
|---|---:|---:|---|
| Total Wall Time (374 imgs) | `15.217 s` | **`13.796 s`** | `-1.421 s` (`-9.3%`) |
| **Throughput (FPS)** | `24.58 FPS` | **`27.11 FPS`** | **`+2.53 FPS` (`+10.3%` faster)** |
| Wall Latency Mean | `40.48 ms/img` | **`36.66 ms/img`** | `-3.82 ms/img` |
| Wall Latency Median | **`35.85 ms/img`** | `35.98 ms/img` | `+0.13 ms/img` |
| Wall Latency P95 | `49.66 ms/img` | **`46.99 ms/img`** | `-2.67 ms/img` |
| YOLO Preprocess Mean | `3.16 ms/img` | `3.26 ms/img` | `+0.10 ms/img` |
| YOLO Inference Mean | `19.61 ms/img` | **`15.64 ms/img`** | `-3.97 ms/img` |
| YOLO Postprocess (NMS) Mean | `2.71 ms/img` | **`2.24 ms/img`** | `-0.47 ms/img` |
| Total Detections (`conf >= 0.25`, 374 imgs vs 785 GT) | `69,655` boxes (~186/img) | **`854` boxes (~2.3/img)** | Calibrated output |

### B. Batched Evaluation Speed (`batch=4`, `val` pipeline)

| Stage | Production (`phase5`) | CarDD-4000 New |
|---|---:|---:|
| Preprocess | `0.955 ms/img` | **`0.804 ms/img`** |
| Inference | `7.770 ms/img` | **`3.517 ms/img`** |
| Postprocess (NMS) | `8.958 ms/img` | **`1.571 ms/img`** |
| **Total Pipeline Speed** | `17.685 ms/img` (`56.5 FPS`) | **`5.894 ms/img` (`169.7 FPS`)** |

Because both models share the exact same YOLOv8n backbone (`73` fused layers, `3.13M` params, `8.6 GFLOPs`), the raw network forward pass is inherently similar, but **Production (`phase5`) suffers severe NMS/postprocessing overhead** from generating `69,655` uncalibrated candidate boxes across 374 images—making CarDD-4000 New **10.3% faster at `batch=1`** and **3.0x faster in `batch=4` batched evaluation**.

---

## 7. Representative Visual Predictions (`conf=0.25`)

Side-by-side images saved in `runs/cardd4000/head_to_head_benchmark/visual_predictions/side_by_side/`:

| Test Image | Ground Truth Classes | Prod Boxes (`conf>=0.25`) | New Boxes (`conf>=0.25`) |
|---|---|---:|---|
| `000012.jpg` | `tire flat` | 247 boxes (flood of `dent 1.00`, `lamp broken`) | **1:** `tire flat (0.96)` |
| `000057.jpg` | `tire flat` | 255 boxes | **1:** `tire flat (0.95)` |
| `000042.jpg` | `dent, scratch, crack, glass shatter, lamp broken` | 173 boxes | **6:** `glass shatter (0.93)`, `dent (0.81, 0.66, 0.65, 0.48, 0.25)` |
| `000090.jpg` | `glass shatter` | 257 boxes | **1:** `glass shatter (0.86)` |
| `000040.jpg` | `scratch, lamp broken` | 186 boxes | **1:** `scratch (0.70)` |
| `000082.jpg` | `scratch, lamp broken` | 261 boxes | **1:** `scratch (0.75)` |
| `000044.jpg` | `dent, scratch, crack` | 221 boxes | **4:** `dent (0.78, 0.32)`, `scratch (0.54, 0.31)` |
| `000088.jpg` | `crack` | 196 boxes | **1:** `scratch (0.42)` |
| `000023.jpg` | `dent, scratch` | 154 boxes | **1:** `dent (0.72)` |
| `000033.jpg` | `dent` | 125 boxes | **1:** `dent (0.78)` |
| `000015.jpg` | `scratch` | 98 boxes | **2:** `scratch (0.44, 0.35)` |
| `000224.jpg` | `scratch, glass shatter` | 222 boxes | **1:** `glass shatter (0.91)` |

---

## 8. Conclusion & Approval Gate

1. **Overall & Per-Class Winner:** **CarDD-4000 YOLOv8n** (`runs/cardd4000/yolov8n_full/weights/best.pt`) wins overwhelmingly across all 6 damage classes (`mAP@50 = 0.69093` vs `0.00144`, `mAP@50-95 = 0.53637` vs `0.00040`), eliminates the `69,655`-box false-positive flood caused by `models/phase5/best.pt` being a 1-epoch CPU test checkpoint, and delivers higher inference throughput (`27.11 FPS` vs `24.58 FPS` at `batch=1`).
2. **Safety Status:** Neither checkpoint was modified, backend configuration is unchanged, and no files were committed or pushed.
3. **Next Step (Awaiting Your Explicit Approval):** Approve replacing `models/phase5/best.pt` (after archiving/backing up the existing file) and running ClaimSense AI's backend integration/smoke tests.
