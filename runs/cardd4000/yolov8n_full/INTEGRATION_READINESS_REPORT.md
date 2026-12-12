# ClaimSense AI — CarDD-4000 YOLOv8n Training & Integration-Readiness Report

**Date:** 2026-12-07  
**Experiment Directory:** `runs/cardd4000/yolov8n_full/` (isolated in worktree `train_cardd_damage_model`)  
**Production Baseline Status:** `models/phase5/best.pt` **UNTOUCHED** (`SHA-256: 90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565`)

---

## 1. Dataset Information (`CarDD_4000`)

- **Source COCO Dataset:** `C:\Users\ansh9\Downloads\CarDD_release\CarDD_release\CarDD_COCO`
- **Converted YOLO Dataset:** `C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000`
- **Config File:** `C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\data.yaml`
- **Source-to-Converted Image Integrity Audit:** All 4,000 images across `train2017 -> train` (2,816), `val2017 -> val` (810), and `test2017 -> test` (374) matched **100% bit-for-bit** (`0` missing, `0` extra, `0` dimension mismatches, `0` file size mismatches, `0` SHA-256 mismatches). All 4,000 label files had `0` empty or invalid lines.

| Split | Images | Annotations | `dent` (0) | `scratch` (1) | `crack` (2) | `glass shatter` (3) | `lamp broken` (4) | `tire flat` (5) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Train | 2,816 | 6,211 | 1,806 (29.08%) | 2,560 (41.22%) | 651 (10.48%) | 475 (7.65%) | 494 (7.95%) | 225 (3.62%) |
| Validation | 810 | 1,744 | 501 (28.73%) | 728 (41.74%) | 177 (10.15%) | 135 (7.74%) | 141 (8.08%) | 62 (3.56%) |
| Test (untouched) | 374 | 785 | 236 (30.06%) | 307 (39.11%) | 70 (8.92%) | 71 (9.04%) | 69 (8.79%) | 32 (4.08%) |
| **Total** | **4,000** | **8,740** | **2,543 (29.10%)** | **3,595 (41.13%)** | **898 (10.27%)** | **681 (7.79%)** | **704 (8.05%)** | **319 (3.65%)** |

---

## 2. Hardware and Software Environment

- **GPU:** `NVIDIA GeForce RTX 3050 Laptop GPU` (`4,096 MiB` VRAM)
- **Virtual Environment:** `C:\Users\ansh9\Downloads\CarDD_release\CarDD_release\.venv_yolo`
- **Python:** `3.12.7`
- **PyTorch:** `2.11.0+cu128` (`CUDA available: True`)
- **Ultralytics:** `8.4.229`
- **PyYAML:** `6.0.4`

---

## 3. Model Architecture and Initialization

- **Architecture:** YOLOv8n (`detect` task)
- **Initialization:** Fresh official COCO-pretrained `yolov8n.pt` (`nc=80`, `epoch=-1`, `SHA-256: F59B3D833E2FF32E194B5BB8E08D211DC7C5BDF144B90D2C8412C47CCFC83B36`), head overridden from `nc=80` to `nc=6`.
- **Fused Model Summary (evaluation):** `73 layers`, `3,133,922 parameters`, `0 gradients`, `8.6 GFLOPs`.
- Did **not** initialize from the 2-epoch smoke-test checkpoint.

---

## 4. Training Configuration

Reproducible training script: `scripts/train_cardd4000_yolov8n.py`  
Exact saved run args: `runs/cardd4000/yolov8n_full/args.yaml`

| Parameter | Value | Technical Rationale |
|---|---|---|
| `epochs` | `100` | Full convergence schedule on 2,816 train images |
| `imgsz` | `640` | Standard detection resolution matching VRAM budget |
| `batch` | `4` | Validated in smoke test at 23.1% total VRAM (`945 MiB / 4096 MiB`) |
| `workers` | `2` | Stable multi-process loading on Windows |
| `device` / `amp` | `0` / `True` | CUDA GPU 0 with FP16 Automatic Mixed Precision |
| `seed` / `deterministic` | `42` / `True` | Reproducible initialization and training order |
| `patience` | `20` | Early stopping patience to avoid premature stop on noisy val epochs |
| `optimizer` | `AdamW` | Stable adaptive updates for `batch=4` detection fine-tuning |
| `lr0` / `lrf` / `cos_lr` | `0.001` / `0.01` / `True` | Cosine LR schedule with `3.0` warmup epochs (`weight_decay=0.0005`, `momentum=0.9`) |
| `save_period` | `10` | Periodic checkpoints (`epoch0..epoch90.pt`) + `last.pt` & `best.pt` |
| Damage-preserving aug | `fliplr=0.5`, `hsv_h=0.015`, `hsv_s=0.4`, `hsv_v=0.3`, `translate=0.1`, `scale=0.3`, `mosaic=1.0`, `close_mosaic=10` | Disabled `flipud`, `degrees`, `shear`, `perspective`, `mixup`, `copy_paste`, and `erasing` to preserve vehicle orientation and subtle damage geometry |

---

## 5. Training Duration & Hardware Telemetry

- **Total Execution Time:** `6,110.99 s` (`101.85 min`; Epoch 100 completed at `6,081.44 s` in `results.csv`)
- **Epochs Completed:** `100 / 100` (early stopping did not trigger because best fitness occurred at Epoch 80, within the 20-epoch patience window)
- **Peak PyTorch VRAM:** `542.08 MiB` allocated / `812.00 MiB` reserved
- **System GPU Telemetry (`nvidia-smi`, 606 samples @ 10s, `gpu_telemetry.csv`):**
  - Peak VRAM Used: `945.0 MiB / 4,096.0 MiB` (`23.1%`)
  - GPU Utilization: `51.91%` average, `77.0%` max
  - GPU Temperature: `37.0°C` min, `81.7°C` avg, `87.0°C` max
  - Power Draw: `55.7 W` avg, `62.4 W` max

---

## 6. Best Epoch & Training Curve Analysis

- **Best Epoch (Model Selection):** **Epoch 80** (selected by Ultralytics default fitness `0.1 * mAP@50 + 0.9 * mAP@50-95`)
  - Epoch 80 validation metrics in `results.csv`: `Precision = 0.75378`, `Recall = 0.66438`, `mAP@50 = 0.69166`, `mAP@50-95 = 0.54496`
  - Peak `mAP@50` in `results.csv` occurred at **Epoch 90** (`0.69221`, with `mAP@50-95 = 0.53938`).

### Milestone Training Progression (`results.csv`)

| Epoch | Time (s) | `train/box` | `train/cls` | `train/dfl` | `val/box` | `val/cls` | `val/dfl` | Precision | Recall | mAP@50 | mAP@50-95 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 89.1 | 1.6463 | 2.8377 | 1.8197 | 1.8530 | 3.2386 | 2.0357 | 0.3773 | 0.2662 | 0.2268 | 0.1514 |
| 10 | 615.6 | 1.3505 | 1.9391 | 1.5832 | 1.4206 | 1.8548 | 1.5918 | 0.5803 | 0.5611 | 0.5702 | 0.4262 |
| 25 | 1495.3 | 1.2038 | 1.6015 | 1.4455 | 1.3256 | 1.6336 | 1.4978 | 0.5998 | 0.6200 | 0.6206 | 0.4780 |
| 50 | 2977.9 | 1.0421 | 1.2100 | 1.3117 | 1.2750 | 1.3825 | 1.4537 | 0.6905 | 0.6536 | 0.6672 | 0.5210 |
| 75 | 4531.9 | 0.8902 | 0.9399 | 1.2027 | 1.2662 | 1.3289 | 1.4681 | 0.7127 | 0.6719 | 0.6857 | 0.5383 |
| **80 (Best)** | **4838.6** | **0.8751** | **0.9010** | **1.1885** | **1.2656** | **1.3221** | **1.4589** | **0.7538** | **0.6644** | **0.6917** | **0.5450** |
| 90 | 5453.6 | 0.8435 | 0.8372 | 1.1620 | 1.2677 | 1.3244 | 1.4626 | 0.7813 | 0.6512 | 0.6922 | 0.5394 |
| 100 | 6081.4 | 0.7480 | 0.6276 | 1.0664 | 1.2842 | 1.3484 | 1.4834 | 0.7422 | 0.6653 | 0.6805 | 0.5381 |

**Convergence & Overfitting Analysis:**
- Training and validation box, classification, and DFL losses decreased smoothly from Epoch 1 through Epoch 80 (`val/cls_loss` bottomed at `1.3221` at Epoch 80).
- During Epochs 91–100 (`close_mosaic` active), training losses dropped sharply (`train/cls_loss` `0.837 -> 0.628`) while validation losses nudged slightly higher (`val/cls_loss` `1.324 -> 1.348`, `val/dfl_loss` `1.463 -> 1.483`) and `mAP@50-95` plateaued (`0.5450 -> 0.5381`), indicating mild late-epoch overfitting after Epoch 80. Selecting `best.pt` from Epoch 80 avoids this late overfitting.

---

## 7. Validation Set Metrics (`best.pt`, 810 Images / 1,744 Instances)

Evaluated using `scripts/evaluate_cardd4000_yolov8n.py` (`eval_val/`):

- **Box Precision:** `0.75769`
- **Box Recall:** `0.66226`
- **mAP@50:** `0.69237`
- **mAP@50-95:** `0.54611`
- **Speed per image:** `0.826 ms` preprocess | `5.352 ms` inference | `1.608 ms` postprocess

---

## 8. Untouched Test Set Metrics (`best.pt`, 374 Images / 785 Instances)

Evaluated **once** after model selection was complete (`eval_test/`):

- **Box Precision:** `0.73459`
- **Box Recall:** `0.63759`
- **mAP@50:** `0.69107`
- **mAP@50-95:** `0.53601`
- **Speed per image:** `0.819 ms` preprocess | `4.451 ms` inference | `1.526 ms` postprocess

Validation-to-test generalization is very tight (`mAP@50`: `0.69237` val vs `0.69107` test, Δ = `-0.00130`; `mAP@50-95`: `0.54611` val vs `0.53601` test, Δ = `-0.01010`), confirming no validation leakage or overfitting to the validation split.

---

## 9. Per-Class Evaluation (`best.pt`)

| Class | Val P | Val R | Val AP@50 | Val AP@50-95 | Test P | Test R | Test AP@50 | Test AP@50-95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `dent` (0) | 0.69370 | 0.47705 | 0.54098 | 0.28384 | 0.64148 | 0.56356 | 0.57992 | 0.31632 |
| `scratch` (1) | 0.63087 | 0.47940 | 0.50621 | 0.28113 | 0.62469 | 0.46906 | 0.53950 | 0.29276 |
| `crack` (2) | 0.50782 | 0.33228 | 0.31611 | 0.16201 | 0.49993 | 0.25714 | 0.33271 | 0.17398 |
| `glass shatter` (3) | 0.97024 | 0.96602 | 0.98754 | 0.92416 | 0.91330 | 0.94366 | 0.98051 | 0.91108 |
| `lamp broken` (4) | 0.81513 | 0.81560 | 0.85188 | 0.72569 | 0.79623 | 0.73625 | 0.81138 | 0.65473 |
| `tire flat` (5) | 0.92836 | 0.90323 | 0.95150 | 0.89985 | 0.93192 | 0.85585 | 0.90241 | 0.86722 |

---

## 10. Confusion Matrix Analysis (Test Set)

From `runs/cardd4000/yolov8n_full/eval_test/confusion_matrix_normalized.png` and `evaluation_report.json`:

- **Strong visual classes:** `glass shatter` (99% normalized diagonal), `tire flat` (94%), and `lamp broken` (93%) show minimal inter-class confusion.
- **Surface damage confusion (`dent` / `scratch` / `crack`):**
  - True `crack` instances are confused with `scratch` (11% of true cracks) or missed to `background` (10%).
  - True `dent` and `scratch` cross-confuse (~8% of true dents predicted as `scratch`, ~7% of true scratches predicted as `dent`).
  - Most background false positives (predictions with no matching ground-truth box at IoU threshold) come from `scratch` (47% of background FPs), `dent` (30%), and `crack` (21%).

---

## 11. Training Graphs & Artifacts

Saved in `runs/cardd4000/yolov8n_full/`:
- Training & validation loss / metric curves: `results.png`, `results.csv`
- Validation evaluation plots: `eval_val/confusion_matrix.png`, `eval_val/confusion_matrix_normalized.png`, `eval_val/BoxPR_curve.png`, `eval_val/BoxF1_curve.png`, `eval_val/BoxP_curve.png`, `eval_val/BoxR_curve.png`
- Test evaluation plots: `eval_test/confusion_matrix.png`, `eval_test/confusion_matrix_normalized.png`, `eval_test/BoxPR_curve.png`, `eval_test/BoxF1_curve.png`, `eval_test/BoxP_curve.png`, `eval_test/BoxR_curve.png`

---

## 12. Representative Sample Detection Outputs (`conf=0.25`)

Saved in `runs/cardd4000/yolov8n_full/sample_predictions/` (12 CarDD test images covering all 6 classes):
- `000012.jpg` (`tire flat` GT): detected `tire flat` (`0.9645`)
- `000057.jpg` (`tire flat` GT): detected `tire flat` (`0.9514`)
- `000090.jpg` (`glass shatter` GT): detected `glass shatter` (`0.8555`)
- `000042.jpg` (`dent, scratch, crack, glass shatter, lamp broken` GT): detected `glass shatter` (`0.9282`) and 5 `dent` boxes (`0.8051`, `0.6633`, `0.6536`, `0.4804`, `0.2549`); missed smaller `scratch`/`crack`/`lamp broken`
- `000044.jpg` (`dent, scratch, crack` GT): detected `dent` (`0.7759`, `0.3203`) and `scratch` (`0.5355`); missed hairline fender `crack`
- `000033.jpg` (`dent` GT): detected `dent` (`0.7832`)
- `000023.jpg` (`dent, scratch` GT): detected `dent` (`0.7210`)
- `000015.jpg` (`scratch` GT): detected `scratch` (`0.4395`)
- `000224.jpg` (`scratch, glass shatter` GT): detected `glass shatter` (`0.9085`)
- `000040.jpg` & `000082.jpg` (`scratch, lamp broken` GT): detected `scratch` (`0.6976`, `0.7478`), missed `lamp broken` at `conf=0.25`
- `000088.jpg` (`crack` GT): predicted `scratch` (`0.4214`)

---

## 13. Limitations and Observations

1. **Class Imbalance Did Not Hurt Distinct Classes:** Despite `tire flat` having only 3.65% of annotations (319 total) and `glass shatter` 7.79% (681 total), both achieved >0.90 AP@50 on the untouched test set because their visual features are structurally distinct.
2. **Hardest Class (`crack`):** `crack` is the primary bottleneck (Test `AP@50 = 0.33271`, `AP@50-95 = 0.17398`, `Recall = 0.25714`), frequently confused with `scratch` or missed when thin/hairline at `640px` resolution.
3. **Fine-Grained Localization (`dent` & `scratch`):** `dent` (`AP@50 = 0.57992`, `AP@50-95 = 0.31632`) and `scratch` (`AP@50 = 0.53950`, `AP@50-95 = 0.29276`) have strong recall when salient, but lower `AP@50-95` due to diffuse/ambiguous box boundaries and partial overlap.
4. **Lightweight Backbone Ceiling:** YOLOv8n (`3.13M` params, `8.6 GFLOPs`) runs at `~4.5 ms/img` batched inference (`~14–26 ms/img` single-image GPU), but a nano backbone at `640px` limits fine hairline crack sensitivity compared to `yolov8s`/`yolov8m` or higher input resolution (`960–1024px`).

---

## 14. Final Checkpoint Location

- **Best Checkpoint:** `C:\Users\ansh9\.gemini\antigravity\worktrees\Claimsense Ai\train_cardd_damage_model\runs\cardd4000\yolov8n_full\weights\best.pt` (`6,492,970` bytes)
- **Last Checkpoint:** `C:\Users\ansh9\.gemini\antigravity\worktrees\Claimsense Ai\train_cardd_damage_model\runs\cardd4000\yolov8n_full\weights\last.pt` (`6,492,970` bytes)
- **Ultralytics Load Verification:** Passed (`YOLO(best.pt)` loaded `detect` model with exact 6-class mapping `{0: 'dent', 1: 'scratch', 2: 'crack', 3: 'glass shatter', 4: 'lamp broken', 5: 'tire flat'}`).

---

## 15. SHA-256 Hashes

- **New Candidate `best.pt`:** `b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e`
- **New Candidate `last.pt`:** `8145fd8878a09f0adfd625ff7881d29d80dbab6d905c5e0e36189258f716ecf4`
- **Production `models/phase5/best.pt` (untouched):** `90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565`

---

## 16. Integration Recommendation

**Status: CANDIDATE READY FOR SHADOW / REGRESSION TESTING (DO NOT AUTO-PROMOTE TO PRODUCTION).**

1. **Before replacing `models/phase5/best.pt`:** Run a head-to-head regression benchmark comparing `models/phase5/best.pt` vs the new `CarDD_4000` `best.pt` on:
   - ClaimSense AI's existing production validation/regression suite (including `CarDD_300` / domain-adaptation benchmarks and any downstream severity/cost-estimation pipeline checks).
   - Confidence-threshold calibration per class (especially checking `crack`, `dent`, `scratch`, and `lamp broken` operating thresholds for backend claim triage).
2. **Future Accuracy Upgrade Path (if higher `crack`/`scratch` recall is needed):** Consider training `yolov8s` at `imgsz=640` or `yolov8n` at `imgsz=960` (`batch=2` to fit 4 GB VRAM) once this baseline is benchmarked against production.
