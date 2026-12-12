# ClaimSense AI — Controlled Integration & Regression Report (CarDD-4000 YOLOv8n)

**Date:** 2026-12-07  
**Branch / Worktree:** `train_cardd_damage_model` (`C:\Users\ansh9\.gemini\antigravity\worktrees\Claimsense Ai\train_cardd_damage_model`)  
**Production Checkout Status:** `C:\Users\ansh9\Desktop\Claimsense Ai` **100% UNMODIFIED** | `models/phase5/best.pt` **PRESERVED UNTOUCHED**  
**Git Status:** Uncommitted & unpushed (awaiting final user approval)

---

## 1. Phase 1 Investigation Summary (Model Loading & Phase 5 Metadata)

- **Backend model resolution (`backend/services/vision/damage_detector.py`):**
  - `VehicleDamageDetector._resolve_model_path()` previously searched hardcoded repository paths starting with `models/phase5/best.pt`, `models/vehicle_damage/best.pt`, etc.
  - `VehicleDamageDetector` defaulted `self.device = "cpu"`, `conf_threshold = 0.15`, and `iou_threshold = 0.45`, mapping class IDs via `CARDD_CLASS_NAMES = {0: "dent", 1: "scratch", 2: "crack", 3: "glass shatter", 4: "lamp broken", 5: "tire flat"}`.
  - `backend/config.py` previously had no model-path or inference-device configuration setting.
- **Why `models/phase5/best.pt` metadata showed 1 epoch of CPU training:**
  - SHA-256 verification proved that `models/phase5/best.pt` and `models/vehicle_damage/best.pt` (`90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565`) are **byte-for-byte identical** to `runs/detect/models/test_run/test_epoch/weights/best.pt`.
  - Its embedded checkpoint metadata confirms it came from a 1-epoch CPU smoke run (`epochs=1`, `imgsz=416`, `batch=16`, `device='cpu'`, `CarDD_300`, `val/cls_loss=344.07`, `mAP@50=0.00271`), explaining its uncalibrated false-positive flooding in the head-to-head benchmark.

---

## 2. Phase 2 Safe Model Integration (Isolated Worktree)

### Checkpoint Paths & Hashes
- **Old (preserved untouched):**
  - `models/phase5/best.pt` (`SHA-256: 90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565`)
- **New (added under separate filename):**
  - Source training artifact: `runs/cardd4000/yolov8n_full/weights/best.pt`
  - Integrated path: `models/cardd4000/yolov8n_best.pt` (`6,492,970` bytes, `SHA-256: b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e`)

### Exact Modified Application Files
1. **`backend/config.py`:**
   - Added `DAMAGE_MODEL_PATH = os.getenv("DAMAGE_MODEL_PATH", "models/cardd4000/yolov8n_best.pt").strip()`
   - Added `DAMAGE_MODEL_DEVICE = os.getenv("DAMAGE_MODEL_DEVICE", "cpu").strip() or "cpu"` (defaults to `"cpu"` to preserve API/test backward compatibility; configurable via env var for GPU deployment).
2. **`backend/services/vision/damage_detector.py`:**
   - Imported `Config`; updated `VehicleDamageDetector.__init__` to accept optional `device` defaulting to `Config.DAMAGE_MODEL_DEVICE`.
   - Strengthened class-mapping validation from `len(names) == 6` to exact dict equality `normalized_names == CARDD_CLASS_NAMES`.
   - Updated `_resolve_model_path(candidate_path)` to honor explicit caller `candidate_path` first (preserving explicit path tests), then `Config.DAMAGE_MODEL_PATH`, then `models/cardd4000/yolov8n_best.pt` ahead of `models/phase5/best.pt`.
   - Preserved `model_name="YOLOv8n-CarDD"`, `model_version="v1.0"`, `detection_method="yolov8_cardd"`, `conf_threshold=0.15`, `iou_threshold=0.45`, and all unrelated OCR, NLP, verification, and verdict modules untouched.

---

## 3. Phase 3 Regression Suite Results (`pytest tests/ --ignore=tests/load -v`)

**Summary:** **`216 passed, 1 skipped, 14 subtests passed, 0 failed, 0 errors`** in `167.47 s` (`02:47`).

| Test Module | Passed | Skipped | Failed | Coverage Scope |
|---|---:|---:|---:|---|
| `tests/test_auth.py` | 11 | 0 | 0 | Signup, login, password complexity, session lifecycle |
| `tests/test_claims.py` | 12 | 0 | 0 | Claim submission workflow, upload validation, claim retrieval |
| `tests/test_database.py` | 4 | 0 | 0 | SQLite schema, relationships, legacy migration |
| `tests/test_document_processing.py` | 13 | 0 | 0 | OCR/PDF/DOCX/TXT extraction, FUNSD/SROIE/CarDD eval, image forensic check |
| `tests/test_e2e.py` | 13 | 0 | 0 | Full E2E: auth, claim submission, policy lookup, vision, OCR, NLP, cross-source verification, PDF report |
| `tests/test_health.py` | 4 | 0 | 0 | Liveness, readiness, health endpoints |
| `tests/test_load_validation.py` | 5 | 0 | 0 | Load test config and validation harness |
| `tests/test_ownership_and_receipt.py` | 6 | 0 | 0 | Claim ownership, policy lookup authorization, PDF receipt |
| `tests/test_phase11_production.py` | 12 | 0 | 0 | WSGI, security headers, WAL pragma, backup, report freeze |
| `tests/test_phase12_async.py` | 11 | 0 | 0 | Async task queue and worker execution |
| `tests/test_phase5_vision.py` | 29 | 1 | 0 | Model loading, YOLO inference, API endpoints, idempotency, DB persistence, PDF Page 5 |
| `tests/test_phase6_nlp.py` | 14 | 0 | 0 | NLP preprocessing, entity/event extraction, chronology, classification |
| `tests/test_phase7_cross_source_failures.py` | 18 | 0 | 0 | Cross-source failure/resilience scenarios |
| `tests/test_phase7_verification.py` | 32 | 0 | 0 | Cross-source verification, scoring, final assessment/verdict, PDF Page 7 |
| `tests/test_pipeline_and_ux_fixes.py` | 3 | 0 | 0 | Null-confidence safety, async detached-instance safety, narrative visibility |
| `tests/test_replacement_damage_bugfix.py` | 15 | 0 | 0 | Replacement image upload, re-analysis, authorization boundaries |
| `tests/test_security.py` | 8 | 0 | 0 | CORS, CSRF, rate limiting, path traversal, magic-byte validation |
| `tests/test_ui_redesign.py` | 6 | 0 | 0 | UI findings table, modal, summary cards |

- **Skipped test (`1`):** `tests/test_phase5_vision.py::Phase5VisionTestSuite::test_kcm0_history_and_integrity_preserved` — skips cleanly when the historical `uploads/CLM-20261116-KCM0` folder is absent in the isolated worktree.

---

## 4. Phase 4 API Compatibility, Visual & Performance Verification

Executed via `scripts/verify_phase4_integration.py` (outputs saved to `runs/cardd4000/integration_verification/phase4_verification_report.json`):

### API Compatibility Check
- `GET /api/vision/status` → `HTTP 200`, `status="ready"`, `model_available=true`, `model_name="YOLOv8n-CarDD"`, `model_version="v1.0"`, `detection_method="yolov8_cardd"`, `model_path="...\models\cardd4000\yolov8n_best.pt"`, `device="cpu"`, `classes={0..5}`.
- `POST /api/claims` (with `000042.jpg`) → `HTTP 201`; automatic damage detection ran cleanly.
- `POST /api/claims/<id>/analyze-damage` (`conf_threshold=0.15`) → `HTTP 200` (idempotently reused persisted `7` detections: `glass shatter (0.9282)` + 6 `dent` boxes).
- `GET /api/claims/<id>/damage-analysis` → `HTTP 200` (`analyzed=true`); `GET /api/claims/<id>/annotated-image` → `HTTP 200` (`169,687` bytes JPEG).

### Before vs. After Representative Examples (`conf=0.15`, `iou=0.45`, all 6 CarDD classes)

| Target Class | Image | GT Classes | Before (`phase5`) Detections | After (`CarDD-4000`) Detections |
|---|---|---|---|---|
| `dent` | `000033.jpg` | `dent` | 34 boxes (4 classes, max `1.00`) | **3:** `dent (0.7829, 0.2363)`, `scratch (0.2087)` |
| `scratch` | `000015.jpg` | `scratch` | 37 boxes (`crack`, `dent`, `glass shatter`, max `1.00`) | **1:** `scratch (0.4396)` |
| `crack` | `000044.jpg` | `dent`, `scratch`, `crack` | 42 boxes (4 classes, max `1.00`) | **3:** `dent (0.7760, 0.3205)`, `scratch (0.5356)` *(hairline crack missed)* |
| `glass shatter` | `000090.jpg` | `glass shatter` | 69 boxes (5 classes, max `1.00`) | **1:** `glass shatter (0.8555)` |
| `lamp broken` | `000040.jpg` | `scratch`, `lamp broken` | 41 boxes (5 classes, max `1.00`) | **2:** `scratch (0.6987)`, `lamp broken (0.1905)` |
| `tire flat` | `000012.jpg` | `tire flat` | 34 boxes (4 classes, max `1.00`) | **1:** `tire flat (0.9645)` |

Predictions match the earlier head-to-head benchmark outputs (and lowering from benchmark visualization `conf=0.25` to backend default `conf=0.15` additionally surfaced `lamp broken (0.1905)` on `000040.jpg`).

### Latency & GPU Memory (6-Image Backend `VehicleDamageDetector.detect_damage` Pass)
- **Before (`phase5`, CPU):** `180.67 ms` mean (note: includes OpenCV preprocessing + quality check + PIL load)
- **After (`CarDD-4000`, CPU):** `251.72 ms` mean
- **After (`CarDD-4000`, CUDA GPU 0):** `115.92 ms` mean (`52.73 ms – 222.11 ms` including preprocessing/quality checks)
- **GPU Peak VRAM (`VehicleDamageDetector` single-image inference):** `27.27 MiB` allocated / `40.00 MiB` reserved

---

## 5. Integration Limitations & Observations

1. **Hairline `crack` Sensitivity:** On `000044.jpg` (and consistent with `0.330` test AP@50 in the benchmark), thin hairline cracks at `640px` remain difficult for YOLOv8n and can be missed or labeled as `scratch`.
2. **Default Device (`cpu` vs. GPU):** `DAMAGE_MODEL_DEVICE` defaults to `"cpu"` in `backend/config.py` so existing backend unit tests asserting `detector.device == "cpu"` pass unchanged; production deployments with CUDA available can set `DAMAGE_MODEL_DEVICE=0` via environment variable without code edits.
3. **Production Checkout Untouched:** All changes exist solely in the `train_cardd_damage_model` worktree; `C:\Users\ansh9\Desktop\Claimsense Ai` has not been modified.

---

## 6. Git Working-Tree Status & Diff Summary

- **Modified tracked files:** `backend/config.py`, `backend/services/vision/damage_detector.py`
- **Untracked files:** `runs/cardd4000/`, `scripts/train_cardd4000_yolov8n.py`, `scripts/evaluate_cardd4000_yolov8n.py`, `scripts/benchmark_head_to_head.py`, `scripts/verify_phase4_integration.py` (plus gitignored `models/cardd4000/yolov8n_best.pt` and staged test fixtures)
- **Commits / Pushes / Merges:** None (`0` commits, `0` pushes, `0` merges).
