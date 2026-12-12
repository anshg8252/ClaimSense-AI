# ClaimSense AI — EXP-01 & EXP-02 Validation Comparison Report

**Date:** 2026-12-10  
**Worktree:** `C:\Users\ansh9\.gemini\antigravity\worktrees\Claimsense Ai\train_cardd_damage_model`  
**Runner Script:** `scripts/run_cardd4000_opt_experiments.py`  
**Evaluation Split:** Strictly **`CarDD_4000/val`** (`810` images, `1,744` annotations). The untouched `test` split (`374` images) was **not accessed**.  
**Hardware:** `NVIDIA GeForce RTX 3050 Laptop GPU` (`4,096 MiB` VRAM)

---

## 1. Execution Status & Safeguard Verification

| Experiment | Output Directory | Status | Epochs | Best Epoch (Fitness / mAP@50) | Duration | Peak PyTorch VRAM (Alloc / Reserved) | Peak `nvidia-smi` VRAM | GPU Temp (Avg / Max) | Best Checkpoint SHA-256 |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| **Baseline `640px`** | `runs/cardd4000/yolov8n_full/` | `PASSED` | 100 | **80** / 90 | `101.85 min` | `542.1 / 812.0 MiB` | `945.0 MiB` (23.1%) | `81.7°C / 87.0°C` | `b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e` |
| **EXP-01 Smoke** | `runs/cardd4000/opt_exp01_smoke/` | `PASSED` | 2 | 2 / 2 | `3.72 min` | `801.4 / 1304.0 MiB` | `1437.0 MiB` (35.1%) | `59.7°C / 77.0°C` | — |
| **EXP-01 (`n @ 800`)** | `runs/cardd4000/opt_exp01_n800/` | `PASSED` | 100 | **90** / 87 | `128.68 min` | `801.4 / 1304.0 MiB` | `1437.0 MiB` (35.1%) | `69.6°C / 76.0°C` | `06a6b53c7230b527337bdd41612506349e418306c20237e45658e7077e0de6a5` |
| **EXP-02 (`n @ 800` crack aug)** | `runs/cardd4000/opt_exp02_n800_crack_aug/` | `PASSED` | 100 | **96** / 97 | `137.12 min` | `801.4 / 1304.0 MiB` | `1437.0 MiB` (35.1%) | `67.9°C / 76.0°C` | `9592e14a2a9e35909d718a33c0d626473c496a760250d8c5973f5b57c015a84e` |

- **Safeguards Confirmed:**
  - Zero CUDA OOM errors or silent parameter changes (`batch=4` maintained throughout).
  - Baseline `640px` checkpoint (`b70d917c...`) and production `models/phase5/best.pt` (`90d489e4...`) verified **100% untouched** via SHA-256 before and after every run.
  - All required artifacts (`args.yaml`, `results.csv`, `results.png`, `gpu_telemetry.csv`, `weights/best.pt`, `weights/last.pt`, `eval_val/` plots & confusion matrices) saved per experiment.

---

## 2. Overall Validation Metrics (`CarDD_4000/val`, 810 Images / 1,744 Instances)

| Model | `imgsz` | Augmentations | Precision | Recall | mAP@50 | mAP@50-95 | Δ mAP@50 vs `640px` | Δ mAP@50-95 vs `640px` | Val Inference Speed (ms/img) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| **Baseline `640px`** | 640 | `mosaic=1.0, close=10, scale=0.3, hsv_s=0.4, hsv_v=0.3` | 0.75769 | 0.66226 | 0.69237 | **0.54611** | — | — | `5.352` ms |
| **EXP-01** | 800 | Identical to baseline (`imgsz=800` only) | **0.78369** | 0.65282 | **0.70060** | 0.53828 | **+0.00823** | `-0.00783` | `6.998` ms |
| **EXP-02** | 800 | `mosaic=0.5, close=20, scale=0.2, hsv_s=0.3, hsv_v=0.25` | 0.72473 | **0.68178** | 0.68395 | 0.52757 | `-0.00842` | `-0.01854` | `7.097` ms |

---

## 3. Per-Class Validation Metrics Comparison

### A. Precision & Recall

| Class | Baseline P | EXP-01 P | EXP-02 P | Baseline R | EXP-01 R | EXP-02 R |
|---|---:|---:|---:|---:|---:|---:|
| `dent` | 0.69370 | **0.71147** | 0.60906 | 0.47705 | 0.47249 | **0.50100** |
| `scratch` | **0.63087** | 0.61159 | 0.51757 | 0.47940 | 0.45638 | **0.51786** |
| `crack` | 0.50782 | **0.56104** | 0.48171 | 0.33228 | 0.36106 | **0.41483** |
| `glass shatter` | 0.97024 | **0.98769** | 0.96819 | 0.96602 | 0.96296 | **0.97037** |
| `lamp broken` | 0.81513 | **0.89993** | 0.82290 | **0.81560** | 0.74468 | 0.78723 |
| `tire flat` | 0.92836 | 0.93044 | **0.94894** | 0.90323 | **0.91935** | 0.89940 |

### B. AP@50 & AP@50-95

| Class | Baseline AP@50 | EXP-01 AP@50 | EXP-02 AP@50 | Δ EXP-01 vs Base | Δ EXP-02 vs Base | Baseline AP@50-95 | EXP-01 AP@50-95 | EXP-02 AP@50-95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `dent` | 0.54098 | **0.54227** | 0.51599 | +0.00129 | -0.02499 | **0.28384** | 0.27537 | 0.27952 |
| `scratch` | **0.50621** | 0.49256 | 0.48648 | -0.01365 | -0.01973 | **0.28113** | 0.26670 | 0.25721 |
| `crack` | 0.31611 | 0.37085 | **0.37526** | **+0.05474** | **+0.05915** | 0.16201 | **0.18535** | 0.18237 |
| `glass shatter` | 0.98754 | **0.99288** | 0.98733 | +0.00534 | -0.00021 | **0.92416** | 0.90085 | 0.91911 |
| `lamp broken` | 0.85188 | **0.85875** | 0.82470 | +0.00687 | -0.02718 | **0.72569** | 0.71080 | 0.67721 |
| `tire flat` | **0.95150** | 0.94632 | 0.91395 | -0.00518 | -0.03755 | **0.89985** | 0.89063 | 0.85001 |

---

## 4. Confusion Matrix & Training Curve Analysis

### Confusion Matrix Comparison (`eval_val/confusion_matrix_normalized.png`)

| Metric / Pattern | Baseline (`640px`) | EXP-01 (`800px`) | EXP-02 (`800px` crack aug) |
|---|---|---|---|
| Normalized Diagonal (`dent` / `scratch` / `crack`) | `0.80` / `0.84` / `0.73` | `0.77` / `0.84` / **`0.76`** | `0.72` / `0.80` / `0.75` |
| Normalized Diagonal (`glass` / `lamp` / `tire`) | `0.99` / `0.92` / `0.97` | **`0.99` / `0.94` / `0.97`** | `0.99` / `0.92` / `0.94` |
| `crack` → `scratch` Confusion | `8%` (`14` instances) | **`5%` (`9` instances)** | **`2%` (`4` instances)** |
| `crack` Missed to Background | `18%` (`31` instances) | **`17%` (`30` instances)** | `21%` (`38` instances) |
| `dent` → `scratch` Confusion | **`9%` (`45` instances)** | `12%` (`60` instances) | `10%` (`48` instances) |
| Background False Positives (`dent` / `scratch` / `crack`) | `10,923` / `18,418` / `8,978` | `7,985` / `14,155` / `5,886` | **`5,169` / `8,657` / `4,229`** |

### Training Dynamics Diagnosis (`results.png` & `results.csv`)
1. **EXP-01 Validated the `800px` Resolution Hypothesis:**
   - Moving from `640` to `800` alone lifted **`crack` AP@50 from `0.31611` to `0.37085` (`+17.3%`)** and **`crack` AP@50-95 from `0.16201` to `0.18535` (`+14.4%`)**, cut `crack -> scratch` confusion from `8%` to `5%`, reduced background false-positive candidates across every surface class, and achieved the highest overall `mAP@50` (`0.70060`) and `Precision` (`0.78369`).
   - Trade-off: `mAP@50-95` dipped slightly (`0.54611 -> 0.53828`), primarily on `glass shatter` (`0.924 -> 0.901`) and `scratch` (`0.281 -> 0.267`).
2. **EXP-02 Revealed a Classic Regularization vs. Recall Trade-off:**
   - Halving mosaic (`1.0 -> 0.5`), lowering scale jitter (`0.3 -> 0.2`), and closing mosaic earlier (`10 -> 20`) raised **`crack` Recall from `0.361` to `0.415`** (`+24.8%` vs `640px`) and overall Recall from `0.653` to `0.682`.
   - **However**, reducing augmentation diversity allowed `yolov8n` to memorize the training set much faster (`train/cls_loss` fell to `0.51` vs `0.63` in EXP-01), stalling `val/cls_loss` at a worse floor (`~1.44` vs EXP-01's `~1.37`) and causing `dent` (`0.711 -> 0.609`), `scratch` (`0.612 -> 0.518`), and `crack` (`0.561 -> 0.482`) precision to drop—lowering overall `mAP@50` to `0.68395`.

---

## 5. Recommendation for the Next Experiment

**Winner Between EXP-01 and EXP-02:** **EXP-01 (`YOLOv8n @ 800px` with full `mosaic=1.0, scale=0.3`)** is clearly stronger overall (`0.70060` vs `0.68395` val mAP@50, `0.78369` vs `0.72473` precision) and retains `~99%` of EXP-02's `crack` AP@50 gain (`0.37085` vs `0.37526`).

**Recommended Next Step (Pending Your Approval):**
1. **Option 1 — Run EXP-04 (`YOLOv8s @ 640px`, 2-epoch smoke first, then 100 epochs):**
   - `EXP-01` and `EXP-02` show that `YOLOv8n` (`3.16M` params) hits a capacity/regularization ceiling around `~0.70` `mAP@50` / `~0.54` `mAP@50-95` (boosting `crack` recall without losing `dent`/`scratch` precision requires stronger visual feature representation, not weaker augmentations).
   - Testing `YOLOv8s` (`11.17M` params, `28.8 GFLOPs`) at `640px` (`batch=4`, `amp=True`, est. `~1.7–2.2 GiB` VRAM) cleanly measures whether `3.5×` backbone capacity resolves `dent ↔ scratch ↔ crack` confusion and improves `mAP@50-95`.
2. **Option 2 — Run EXP-03 (`YOLOv8n @ 800px` with `mosaic=0.8`, `close_mosaic=15`, `cls=0.75`, `weight_decay=0.001`):**
   - If keeping `YOLOv8n` latency is a strict requirement, keep high mosaic diversity (`0.8` instead of `0.5`) while increasing `cls` loss weight (`0.5 -> 0.75`) and `weight_decay` (`0.0005 -> 0.001`) to test if `YOLOv8n @ 800px` can gain `crack` recall without EXP-02's precision loss.

**Stopped after EXP-01 and EXP-02 as instructed. Awaiting your review and approval before starting EXP-03 or EXP-04.**
