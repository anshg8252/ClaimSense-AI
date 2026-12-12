# ClaimSense AI — CarDD-4000 YOLOv8 Optimization Plan

**Date:** 2026-12-07  
**Status:** READ-ONLY INVESTIGATION COMPLETE — Awaiting User Approval Before Executing Any Experiment  
**Hardware:** NVIDIA GeForce RTX 3050 Laptop GPU (`4,096 MiB` total VRAM, `3,933 MiB` free at idle)  
**Test-Set Discipline:** All experiment comparisons, ablation choices, and confidence/NMS calibrations **must use `CarDD_4000/val` (810 images / 1,744 annotations) only**. The untouched `CarDD_4000/test` split (374 images / 785 annotations) remains strictly reserved for final one-time confirmation of the winning candidate.

---

## 1. Current Baseline Summary (`yolov8n_full`)

- **Checkpoint:** `runs/cardd4000/yolov8n_full/weights/best.pt` (Best Epoch: **80** of 100; `SHA-256: b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e`)
- **Architecture:** YOLOv8n (`129` layers unfused / `73` fused, `3,133,922` fused params, `8.6 GFLOPs`), `imgsz=640`, `batch=4`, `amp=True`, `AdamW(lr0=0.001, cos_lr=True)`
- **Observed Resource Usage:** `542.08 MiB` PyTorch peak alloc / `812.00 MiB` reserved (`945.0 MiB / 4,096 MiB` `nvidia-smi`, `23.1%` VRAM), `6,110.99 s` (`101.85 min`) for 100 epochs (`~58–61 s/epoch`)

| Split | Precision | Recall | mAP@50 | mAP@50-95 | `dent` AP@50 | `scratch` AP@50 | `crack` AP@50 | `glass shatter` AP@50 | `lamp broken` AP@50 | `tire flat` AP@50 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Validation** (`810` imgs) | 0.75769 | 0.66226 | 0.69237 | 0.54611 | 0.54098 | 0.50621 | 0.31611 | 0.98754 | 0.85188 | 0.95150 |
| **Test** (`374` imgs, benchmark) | 0.73413 | 0.63872 | 0.69093 | 0.53637 | 0.58136 | 0.53959 | 0.33008 | 0.98028 | 0.81153 | 0.90272 |

---

## 2. Diagnostic Findings: Missed Detections, Class Confusion & Geometry

### A. Training & Validation Curve Diagnosis (`results.csv` & `eval_val`)
- **Convergence:** Training losses (`box: 1.646 -> 0.748`, `cls: 2.838 -> 0.628`, `dfl: 1.820 -> 1.066`) and validation losses (`box: 1.853 -> 1.266`, `cls: 3.239 -> 1.322`, `dfl: 2.036 -> 1.459` at Epoch 80) converged smoothly through Epoch 80.
- **Late-Epoch Overfitting (`Epochs 91–100`):** Once `close_mosaic=10` deactivated mosaic at Epoch 91, `train/cls_loss` dropped sharply (`0.837 -> 0.628`) while `val/cls_loss` rose slightly (`1.324 -> 1.348`) and `mAP@50-95` plateaued (`0.5450 -> 0.5381`).
- **Validation Confusion Matrix (`eval_val/confusion_matrix_normalized.png`):**
  - Strong classes: `glass shatter` (`99%` diag, `1%` miss), `tire flat` (`97%` diag, `2%` miss), `lamp broken` (`92%` diag, `4%` miss).
  - Weak surface-damage classes:
    - `crack`: `73%` diag, **`18%` missed to background**, `8%` confused with `scratch`, `1%` with `dent`; accounts for **`23%`** of all background false positives.
    - `dent`: `80%` diag, `9%` missed to background, **`9%` confused with `scratch`**, `2%` with `crack`; accounts for **`28%`** of background false positives.
    - `scratch`: `84%` diag, `10%` missed to background, `3%` confused with `dent`, `3%` with `crack`; accounts for **`47%`** of background false positives.
  - Validation `BoxR_curve.png` shows `crack` max recall even at `conf=0.001` caps at ~`0.79` and drops steeply below `0.45` by `conf=0.20`, confirming missed feature detection—not merely thresholding.

### B. Empirical Box Geometry & Resolution Loss (`CarDD_4000/train` & `val`)

| Class | Train Anns | Val Anns | Med `sqrt(Area)` @ `640px` (Train / Val) | COCO Small (`<32² px` @ `640`) | Ultra-Thin (`min(w,h) < 16 px` @ `640`) | Med Aspect Ratio | Med Image Area % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `dent` | 1,806 (29.1%) | 501 (28.7%) | `151.7` / `148.2 px` | `3.2%` / `2.6%` | `1.3%` / `0.8%` | `1.45` / `1.42` | `8.26%` / `7.74%` |
| `scratch` | 2,560 (41.2%) | 728 (41.7%) | `123.7` / `130.5 px` | `2.2%` / `1.2%` | `2.3%` / `1.1%` | `1.76` / `1.80` | `5.42%` / `6.20%` |
| `crack` | 651 (10.5%) | 177 (10.1%) | **`51.7` / `53.2 px`** | **`25.5%` / `30.5%`** | **`18.1%` / `18.6%`** | **`1.91` / `2.03`** | **`0.97%` / `1.03%`** |
| `glass shatter` | 475 (7.6%) | 135 (7.7%) | `426.3` / `435.0 px` | `0.0%` / `0.0%` | `0.0%` / `0.0%` | `1.56` / `1.56` | `66.78%` / `68.63%` |
| `lamp broken` | 494 (8.0%) | 141 (8.1%) | `225.7` / `215.3 px` | `0.2%` / `0.0%` | `0.0%` / `0.0%` | `1.75` / `1.67` | `18.59%` / `16.29%` |
| `tire flat` | 225 (3.6%) | 62 (3.6%) | `317.3` / `280.9 px` | `0.0%` / `0.0%` | `0.0%` / `0.0%` | `1.17` / `1.16` | `36.55%` / `28.89%` |

- **Primary Cause #1 — Downscaling Loss & P3 Feature Stride Limit:** Median native image dimensions in `CarDD_4000` are **`1000 × 667` px** (`max = 1000 px`). Resizing to `imgsz=640` retains only `(640/1000)² = 41.0%` of original pixel area (`59%` discarded). Because YOLOv8's finest detection head is **P3 (`stride 8`, `80×80` grid at `640px`)**, `18.1%–18.6%` of `crack` instances (`min_dim < 16 px`, `<2` P3 grid cells wide) lose crisp edge contrast and vanish into background or blend into `scratch`. Increasing `imgsz` to `800` retains `64.0%` of native pixel area (`+56.3%` over `640px`, P3 grid `100×100`).
- **Primary Cause #2 — Co-Located Ground-Truth Overlap (`dent` ↔ `scratch` ↔ `crack`):** Measuring GT pairs with `IoU > 0.1` or `containment > 0.5` shows heavy physical overlap in both `train` and `val`:
  - `dent <-> scratch`: `232` pairs (train), `75` pairs (val)
  - `scratch <-> crack`: `144` pairs (train), `51` pairs (val)
  - `dent <-> lamp broken`: `115` pairs (train), `27` pairs (val)
  - `dent <-> crack`: `76` pairs (train), `16` pairs (val)
  - Sample inspection (`000042.jpg`, `000044.jpg`, `000088.jpg`, `000040.jpg`) confirms: (a) heavily crumpled/scraped panels trigger `dent` on GT `scratch` boxes, (b) torn/punctured bumper cracks (`000088.jpg`) are confused with `scratch`, (c) hairline fender cracks (`000044.jpg`) are missed next to salient `dent` boxes, and (d) `AP@50-95` for `dent` (`0.284`) and `scratch` (`0.281`) lags far behind `AP@50` (`0.541` / `0.506`) due to diffuse box boundaries.

---

## 3. Class Imbalance & Current Augmentation/Hyperparameter Audit

### A. Class Imbalance Assessment
- Although `scratch` (`41.2%`) and `dent` (`29.1%`) outnumber `tire flat` (`3.6%`) by `11.4:1` and `glass shatter` (`7.6%`) by `5.4:1`, **`tire flat` (`0.951` val AP@50) and `glass shatter` (`0.988` val AP@50) are already near ceiling**.
- Conversely, `crack` has **nearly 3× more annotations (`651`) than `tire flat` (`225`)** yet scores worst (`0.316` val AP@50).
- **Conclusion:** Performance disparity is driven by **object scale, thin aspect ratio, and `dent/scratch/crack` boundary ambiguity**, NOT minority class count. Blindly oversampling `tire flat` or applying aggressive inverse-frequency `cls` weighting risks degrading precision on majority surface classes without solving thin-crack visibility.

### B. Current Augmentation & Hyperparameter Critique (`args.yaml`)
1. **`mosaic=1.0` + `scale=0.3` for 90 Epochs:** Four-tile mosaic downscales each source image to ~`320×320` before applying `scale=0.3` (`0.7×–1.3×`), compressing median `crack` boxes (`51.7 px` at `640`) down to **`~18–26 px`** during 90% of training. Reducing `mosaic` probability (`0.5`) and `scale` (`0.2`) with an earlier `close_mosaic` (`20` epochs) preserves full-resolution thin cracks while keeping multi-scale generalization.
2. **Correctly Disabled Distortions:** Keeping `flipud=0.0`, `degrees=0.0`, `shear=0.0`, `perspective=0.0`, `mixup=0.0`, `copy_paste=0.0`, and `erasing=0.0` is sound—specifically:
   - `degrees > 0` expands axis-aligned bounding boxes around diagonal scratches/cracks with background noise.
   - `copy_paste` without segmentation masks in `CarDD_4000` (`detect` labels only) produces rectangular seam artifacts.
3. **Color Jitter (`hsv_s=0.4, hsv_v=0.3`):** Slightly tightening to `hsv_s=0.3, hsv_v=0.25` preserves subtle metallic shading gradients used to distinguish shallow `dent` depressions from surface `scratch` reflections.
4. **Optimizer & Loss Balance (`AdamW`, `lr0=0.001`, `nbs=64`, `box=7.5`, `cls=0.5`, `dfl=1.5`):**
   - With `batch=4` and `nbs=64`, Ultralytics accumulates `16` mini-batches per optimizer step (`44` steps/epoch).
   - Raising `cls` slightly (`0.5 -> 0.75`) and `weight_decay` (`0.0005 -> 0.001`) directly targets the `val/cls_loss` plateau (`1.322`) and `dent/scratch/crack` classification confusion without distorting box regression.
   - Also worth testing `SGD(lr0=0.01, momentum=0.937, cos_lr=True)` vs `AdamW` at `800px` if needed, though keeping optimizer fixed first isolates resolution & augmentation effects cleanly.

---

## 4. YOLOv8s Feasibility & Resource Estimates on RTX 3050 (4 GB VRAM)

| Model | Params | GFLOPs | Config | Est. PyTorch Peak Reserved | Est. Total `nvidia-smi` VRAM (vs `3,933 MiB` free) | Est. Epoch Time | Est. 100-Epoch Wall Time | Feasibility on 4 GB |
|---|---:|---:|---|---|---:|---:|---:|---|
| **Baseline `yolov8n`** | `3.16M` | `8.9` | `imgsz=640, batch=4, amp=True` | `812 MiB` *(measured)* | `945 MiB` *(measured, 23.1%)* | `~59 s` *(measured)* | `101.9 min` *(measured)* | **Verified Safe** |
| **`yolov8n` Hi-Res** | `3.16M` | `8.9` | `imgsz=800, batch=4, amp=True` | `~1.1–1.4 GiB` | `~1.3–1.6 GiB` (`~35–40%`) | `~85–95 s` | `~140–160 min` | **Safe (`batch=4`)** |
| **`yolov8s` Base** | `11.17M` | `28.8` | `imgsz=640, batch=4, amp=True` | `~1.4–1.8 GiB` | `~1.7–2.2 GiB` (`~45–55%`) | `~105–130 s` | `~175–215 min` | **Feasible** (`batch=2` fallback) |
| **`yolov8s` Hi-Res** | `11.17M` | `28.8` | `imgsz=800, batch=2, amp=True` | `~1.3–1.7 GiB` | `~1.6–2.0 GiB` (`~40–50%`) | `~140–170 s` | `~230–280 min` *(use `80 ep`)* | **Feasible at `batch=2`** (`batch=4` risky under WDDM) |

*Note:* Official `yolov8s.pt` (`~22.5 MB`) is not currently cached locally and would need to be downloaded if `EXP-04`/`EXP-05` are approved. `yolov8s` also adds `~3.2×` inference FLOPs (`28.8` vs `8.9 GFLOPs`), which will increase ClaimSense AI's default CPU latency (`~252 ms -> ~600–750 ms`) unless deployed on GPU (`DAMAGE_MODEL_DEVICE=0`).

---

## 5. Controlled Experiment Matrix (Validation-Driven, One Variable at a Time)

All experiments run in isolated directories (`runs/cardd4000/opt_exp*/`), initialized fresh from official COCO weights (`seed=42`, `amp=True`, `device=0`, `workers=2`), evaluated exclusively on **`CarDD_4000/val`**:

| Exp ID | Architecture & `imgsz` | Batch / Epochs / Patience | Controlled Change vs. Previous | Primary Hypothesis | Selection / Success Metrics (on `val` ONLY) |
|---|---|---|---|---|---|
| **EXP-01** | `yolov8n` @ `800` | `batch=4`, `100 ep`, `patience=20` | Only `imgsz: 640 -> 800` (identical `AdamW`, augs, seed) | Higher P3 grid (`100×100`) recovers `<16 px` cracks and sharpens scratch/dent edges | `val` overall `mAP@50` (`>0.715`), `mAP@50-95` (`>0.565`), `crack` AP@50 (`>0.38`) |
| **EXP-02** | `yolov8n` @ `800` | `batch=4`, `100 ep`, `patience=20` | Crack-preserving augs (`mosaic=0.5`, `close_mosaic=20`, `scale=0.2`, `hsv_s=0.3`, `hsv_v=0.25`) | Less mosaic shrinking keeps thin cracks visible during training; earlier mosaic close reduces late overfitting | `val` `crack` Recall & AP@50, `dent`/`scratch` AP@50, smaller `train–val` loss gap in last 20 epochs |
| **EXP-03** | `yolov8n` @ `800` | `batch=4`, `100 ep`, `patience=20` | Loss & regularization (`cls=0.75`, `weight_decay=0.001`) on best of EXP-01/02 | Higher `cls` loss weight + stronger weight decay reduce `dent↔scratch↔crack` confusion and late overfitting | `val` Precision/Recall balance, `val` normalized confusion matrix off-diagonal drop, `mAP@50-95` |
| **EXP-04** | `yolov8s` @ `640` | `batch=4` (2-ep smoke first), `100 ep`, `patience=20` | Backbone capacity `yolov8n -> yolov8s` at `640px` (baseline augs) | `3.5×` more capacity improves semantic separation of `dent` vs `scratch` vs `crack` | Compare directly vs baseline `0.6924` val mAP@50 & vs EXP-01/02 (`800px` `n` vs `640px` `s` Pareto trade-off) |
| **EXP-05** *(conditional)* | `yolov8s` @ `800` | `batch=2` (smoke first), `80 ep`, `patience=15` | Combine `yolov8s` + winning `800px` recipe from EXP-02/03 | Combined capacity + resolution achieves ceiling accuracy on 4 GB VRAM | Only run if EXP-04 improves strongly over EXP-01/02 and fits `<2.2 GiB` VRAM; track accuracy vs CPU/GPU latency |
| **CAL-01** *(post-train)* | Best `val` model | No retraining | Evaluate `val` PR/F1 curves + class-specific `conf` / nested-box suppression on `val` | Eliminates nested duplicate boxes (like `000042.jpg` `Det #7`) without hurting recall | `val` F1, Precision, Recall, false-positive rate per image |

### Final Unbiased Confirmation Gate
Only **after** selecting the single best model (and operating threshold) on `CarDD_4000/val`, run **one** final evaluation on the untouched **`CarDD_4000/test`** split (`374` images / `785` annotations) and a head-to-head comparison against `models/cardd4000/yolov8n_best.pt`.

---

## 6. Concise Recommendation

1. **Best First Step (Highest ROI / Lowest Risk):** Execute a fast 2-epoch VRAM smoke check for **EXP-01 (`YOLOv8n @ 800px, batch=4`)**, then run **EXP-01** and **EXP-02 (`YOLOv8n @ 800px + mosaic=0.5 / close_mosaic=20 / scale=0.2`)** sequentially. Because `crack` (`30.5%` `<32² px` in val) is resolution-starved and `YOLOv8n @ 800px` keeps ClaimSense AI's CPU/GPU deployment fast, `800px` + crack-preserving augmentations directly targets the root cause at ~`1.4 GiB` VRAM.
2. **Secondary Capacity Check:** Only run **EXP-04 / EXP-05 (`YOLOv8s`)** after seeing `YOLOv8n @ 800px` validation results—first verifying `yolov8s` VRAM with a 2-epoch smoke test and weighing its ~`3.2×` higher FLOPs against backend CPU inference latency.
3. **Avoid:** Do **not** apply `copy_paste` (no masks), `degrees > 0`, `erasing > 0`, or aggressive `tire flat`/`glass shatter` oversampling.

**Awaiting your approval to begin with a 2-epoch smoke check and EXP-01 (`YOLOv8n @ 800px`).**
