# ClaimSense AI — EXP-04 Validation Summary (`YOLOv8s @ 640px`)

**Date:** 2026-12-10  
**Output Directory:** `runs/cardd4000/opt_exp04_n640/`  
**Evaluation Split:** Strictly **`CarDD_4000/val`** (`810` images, `1,744` annotations). Untouched `test` split (`374` images) was **not accessed**.

---

## 1. Configuration & Execution Summary

- **Base Weights:** Official COCO-pretrained `yolov8s.pt` (`task=detect`, `nc=80`, `epoch=-1`, `data=coco.yaml`), overridden to `nc=6` (`129` layers unfused, `11,137,922` params, `28.7 GFLOPs`)
- **Hyperparameters (`args.yaml`):** `imgsz=640`, `batch=4`, `epochs=100`, `patience=20`, `workers=2`, `seed=42`, `device=0`, `amp=True`, `AdamW(lr0=0.001, lrf=0.01, weight_decay=0.0005, cos_lr=True, warmup_epochs=3.0)`, `close_mosaic=10`, `mosaic=1.0`, `scale=0.3`, `hsv_s=0.4`, `hsv_v=0.3`, `fliplr=0.5`, `save_period=10`
- **Status:** `PASSED` (`100 / 100` epochs completed, finite losses, zero CUDA/OOM errors)
- **Duration:** `143.54 min` (`8,612.4 s` total; Epoch 100 cumulative `8,582.5 s`)
- **Best Epoch:** **Epoch 85** (both Ultralytics fitness and `mAP@50` peaked at Epoch 85)
- **GPU Telemetry:**
  - PyTorch Peak VRAM: `1,047.4 MiB` allocated / `1,616.0 MiB` reserved
  - `nvidia-smi` Total Peak VRAM: `1,749.0 MiB / 4,096.0 MiB` (`42.7%`)
  - GPU Utilization (`854` samples @ 10s): `65.52%` avg (`85.0%` max)
  - GPU Temperature: `35.0°C` min / `70.2°C` avg / `77.0°C` max
  - Power Draw: `58.8 W` avg (`68.6 W` max)

---

## 2. Validation Metrics vs. Prior Experiments (`CarDD_4000/val`)

| Model | `imgsz` | Best Ep | Precision | Recall | mAP@50 | mAP@50-95 | Val Inference (ms/img) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Baseline `YOLOv8n`** | 640 | 80 | 0.75769 | 0.66226 | 0.69237 | 0.54611 | `5.352` ms |
| **EXP-01 `YOLOv8n`** | 800 | 90 | **0.78369** | 0.65282 | 0.70060 | 0.53828 | `6.998` ms |
| **EXP-02 `YOLOv8n` (crack aug)** | 800 | 96 | 0.72473 | 0.68178 | 0.68395 | 0.52757 | `7.097` ms |
| **EXP-04 `YOLOv8s`** | 640 | **85** | 0.76171 | **0.68971** | **0.71256** | **0.56051** | `8.800` ms |

### Per-Class Validation Breakdown (`EXP-04 best.pt`)

| Class | Precision | Recall | AP@50 | AP@50-95 | Δ AP@50 vs `640px n` | Δ AP@50-95 vs `640px n` |
|---|---:|---:|---:|---:|---:|---:|
| `dent` (0) | 0.69242 | **0.51497** | **0.56411** | **0.29979** | +0.02313 | +0.01595 |
| `scratch` (1) | 0.60534 | **0.53846** | **0.53371** | **0.30085** | +0.02750 | +0.01972 |
| `crack` (2) | 0.45255 | **0.40632** | 0.36812 | **0.19184** | +0.05201 | +0.02983 |
| `glass shatter` (3) | 0.96766 | **0.98519** | **0.99760** | **0.94109** | +0.01006 | +0.01693 |
| `lamp broken` (4) | 0.87662 | 0.80625 | **0.87453** | **0.74421** | +0.02265 | +0.01852 |
| `tire flat` (5) | **0.97566** | 0.88710 | 0.93732 | 0.88527 | -0.01418 | -0.01458 |

---

## 3. Confusion Matrix & Training Curve Observations

- **Confusion Matrix (`eval_val/confusion_matrix_normalized.png`):**
  - `crack -> scratch` confusion dropped to **`3%` (`5` instances)** vs `8%` (`14`) in the `640px` `YOLOv8n` baseline.
  - Background false-positive counts dropped sharply vs `640px` `YOLOv8n` (`dent`: `4,668` vs `10,923`; `scratch`: `7,066` vs `18,418`; `crack`: `4,006` vs `8,978`).
  - `dent -> scratch` remains `10%` (`49` instances), and `21%` of true `crack` boxes (`37`) are missed to background at `640px`.
- **Training Curves (`results.png`):**
  - `val/cls_loss` reached `1.2801` at Epoch 73 (`1.2992` at Epoch 85), improving upon `YOLOv8n @ 640px` (`1.3221`) and `EXP-01 YOLOv8n @ 800px` (`1.3744`).
  - Mild overfitting appeared in Epochs 91–100 after `close_mosaic=10` (`train/cls_loss` `0.61 -> 0.40` while `val/dfl_loss` crept `1.52 -> 1.54`); Epoch 85 `best.pt` cleanly avoids late degradation.

---

## 4. Checkpoints & Safeguard Integrity

- **`best.pt`:** `runs/cardd4000/opt_exp04_n640/weights/best.pt` (`22,505,450` bytes, `SHA-256: 691be3124f59f17e621a4f35221c16386bb96d33b4e99a058611a24231dc8003`)
- **`last.pt`:** `runs/cardd4000/opt_exp04_n640/weights/last.pt` (`22,505,450` bytes, `SHA-256: be030754b29d2dcf9985042cde6d3330dae1ee6308a42b89c7856364593e620c`)
- **All prior checkpoints verified untouched:** `models/phase5/best.pt` (`90d489e4...`), `640px` baseline (`b70d917c...`), EXP-01 (`06a6b53c...`), EXP-02 (`9592e14a...`).
- **No integration, commit, merge, or push performed.**
