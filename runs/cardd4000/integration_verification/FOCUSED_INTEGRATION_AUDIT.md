# Focused Integration Audit Report — CarDD-4000 YOLOv8n

**Date:** 2026-12-07  
**Worktree:** `C:\Users\ansh9\.gemini\antigravity\worktrees\Claimsense Ai\train_cardd_damage_model`  
**Audit Data:** `runs/cardd4000/integration_verification/focused_audit_report.json`

---

## 1. Model Path Resolution (`base_dir`, Absolute & Relative Paths)

- `Config.BASE_DIR` and `Path(damage_detector.__file__).resolve().parents[3]` both resolve identically to `C:\Users\ansh9\.gemini\antigravity\worktrees\Claimsense Ai\train_cardd_damage_model` (`base_dirs_match = true`).
- Hardened `VehicleDamageDetector._resolve_model_path()` in `backend/services/vision/damage_detector.py` so `base_dir` is used for both relative `candidate_path` arguments and `DAMAGE_MODEL_PATH` overrides regardless of the caller's working directory, and returns `.resolve()` consistently.
- Verified with `os.chdir(tempfile.gettempdir())`:
  - Relative `candidate_path="models/phase5/best.pt"` → resolves to `<worktree>\models\phase5\best.pt`
  - Absolute `candidate_path="<worktree>\models\phase5\best.pt"` → resolves cleanly
  - Default (`candidate_path=None`) → resolves to `<worktree>\models\cardd4000\yolov8n_best.pt`
  - Runtime `DAMAGE_MODEL_PATH` overrides (relative & absolute) → resolve cleanly.

---

## 2. CUDA (`DAMAGE_MODEL_DEVICE=0`) and CPU (`DAMAGE_MODEL_DEVICE=cpu`) Inference

Verified in isolated subprocesses loading `VehicleDamageDetector.get_instance()` on `000012.jpg` (`conf=0.15`, `iou=0.45`):

| Env `DAMAGE_MODEL_DEVICE` | `detector.device` | `res["device"]` | Detections | Highest Conf | CUDA Peak Alloc |
|---|---|---|---|---:|---:|
| `0` | `"0"` | `"0"` | `1` (`tire flat`) | `0.9645` | `26.26 MiB` |
| `cpu` | `"cpu"` | `"cpu"` | `1` (`tire flat`) | `0.9645` | `0.00 MiB` |

---

## 3. Standalone vs. Integrated Latency Under Equivalent Conditions

Measured across **25 CarDD test images** (after 5 warmup images) under identical settings (`imgsz=640`, `conf=0.15`, `iou=0.45`, `half=False` FP32):

| Device | `load_and_preprocess` + `assess_image_quality` (CPU) | Standalone `YOLO.predict` FP32 | Integrated `detect_damage` | Standalone FP16 (`half=True`) |
|---|---:|---:|---:|---:|
| **CPU** | `36.70 ms` | `49.67 ms` (`47.35 ms` med, `20.13 FPS`) | `74.38 ms` (`74.78 ms` med, `13.44 FPS`) | — |
| **CUDA GPU 0** | `41.22 ms` | `35.26 ms` (`24.67 ms` med, `28.36 FPS`) | `59.47 ms` (`60.25 ms` med, `16.81 FPS`) | `43.09 ms` (`23.81 ms` med, `23.21 FPS`) |

**Key Takeaway:** On GPU, ~69% of `VehicleDamageDetector.detect_damage()` wall time (`~41 ms` of `59.5 ms`) comes from CPU-side PIL image decoding, EXIF transpose, and OpenCV `assess_image_quality` (`Laplacian` + `medianBlur`), while the neural inference forward pass itself takes `~24–25 ms` median.

---

## 4. Investigation of the 7 Detections on Sample `000042.jpg`

`000042.jpg` (`1000x667`) has **12 ground-truth boxes** (`2` `dent`, `6` `scratch`, `2` `crack`, `1` `glass shatter`, `1` `lamp broken`). At `conf=0.15, iou=0.45`, the model outputs **7 boxes** (`1` `glass shatter` + `6` `dent`):

1. **Det #1 (`glass shatter`, `0.9282`):** Exact match to GT #11 `glass shatter` (`IoU = 0.9184`, `containment = 0.9863`).
2. **Det #6 (`dent`, `0.2544`):** Exact match to GT #1 `dent` on door (`IoU = 0.8163`, `containment = 1.0000`).
3. **Nested duplicate (`Det #4` vs. `Det #7` on front fender):**
   - `Det #4` (`dent`, `0.6531`, `[187.7, 270.0, 335.2, 439.6]`, `25,016 px²`) covers the wider crumpled fender (`IoU = 0.3320`, `containment = 1.0000` with GT #2 `dent`).
   - `Det #7` (`dent`, `0.2430`, `[248.0, 331.4, 336.2, 439.0]`, `9,490 px²`) tightly matches GT #2 `dent` (`IoU = 0.8510`), with **`98.87%` of its area contained inside `Det #4`**.
   - Because pairwise `IoU(Det #4, Det #7) = 0.3735 < iou_threshold (0.45)`, standard IoU NMS does not suppress `Det #7`. Raising `conf >= 0.25` filters out `Det #7` (`0.2430`), leaving `Det #4`.
4. **Class confusion on heavily crumpled scraped panels (`dent` predicted on GT `scratch`):**
   - `Det #2` (`dent`, `0.8052`) overlaps GT #7 `scratch` on the hood (`IoU = 0.5153`, `containment = 1.0000`).
   - `Det #3` (`dent`, `0.6627`) overlaps GT #3 `scratch` on the roof header (`IoU = 0.7360`, `containment = 0.8614`).
   - `Det #5` (`dent`, `0.4802`) overlaps GT #5 `scratch` on the bumper corner (`IoU = 0.4085`, `containment = 1.0000`).

---

## 5. Validation-Set Confidence Threshold & NMS Behavior (Zero Test Tuning)

Evaluated strictly on the **810-image validation split (`val`)**:

| Configuration | Precision | Recall | mAP@50 | mAP@50-95 | Notes |
|---|---:|---:|---:|---:|---|
| `conf=0.001, iou=0.70` | 0.75769 | 0.66226 | 0.69428 | 0.54691 | Standard YOLO mAP eval baseline |
| `conf=0.15, iou=0.45` | **0.76931** | **0.66373** | 0.65522 | 0.52210 | Current backend default; higher precision than `iou=0.70` |
| `conf=0.25, iou=0.45` | 0.76931 | 0.66373 | 0.63612 | 0.51192 | Clean preview threshold; filters sub-`0.25` nested boxes |
| `conf=0.411, iou=0.45` | 0.77737 | 0.65645 | 0.61113 | 0.49925 | Val `BoxF1_curve.png` peak F1 (`0.70`) |
| `conf=0.15, iou=0.70` | 0.75769 | 0.66226 | 0.65552 | 0.52589 | Looser NMS lowers precision slightly vs `iou=0.45` |

Keeping `conf_threshold=0.15` and `iou_threshold=0.45` preserves API and E2E test compatibility without tuning on the test set.

---

## 6. Post-Fix Regression Suite & Production Integrity

- **Full regression suite (`pytest tests/ --ignore=tests/load -v`):** **`216 passed, 1 skipped, 14 subtests passed, 0 failed`** in `113.48 s` (skipped: `test_kcm0_history_and_integrity_preserved`, which expects local `uploads/CLM-20261116-KCM0`).
- **Original production checkout (`C:\Users\ansh9\Desktop\Claimsense Ai`):** `0` modified tracked files; `models/phase5/best.pt` SHA-256 unchanged (`90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565`).
- **Git status in worktree:** Only `backend/config.py` and `backend/services/vision/damage_detector.py` modified; nothing committed, merged, or pushed.
