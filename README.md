# ClaimSense AI

**AI-Powered Insurance Claim Verification Using Image, Document & Narrative Intelligence**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.0%2B-000000?logo=flask&logoColor=white)
![YOLOv8s](https://img.shields.io/badge/Active%20CV%20Model-YOLOv8s--CarDD%20(EXP--04)-00A8E8)
![Tests](https://img.shields.io/badge/Tests-265%20Passed%20%7C%2011%20Clean--Clone%20Skips%20(276%20Total)-2EA44F)
![Milestone](https://img.shields.io/badge/Status-Consolidated%20on%20main%20(EXP--04%20%2B%20Final%20Verdict)-1F6FEB)
![License](https://img.shields.io/badge/Domain-Academic%20Decision%20Support-6E7681)

---

## 1. Project Overview

**ClaimSense AI** is an academic, multi-modal motor insurance claim verification and decision-support platform built with **Flask**, **SQLAlchemy (SQLite WAL)**, **Tesseract / PyMuPDF / python-docx OCR**, **Ultralytics YOLOv8**, deterministic **NLP & Event Chronology**, a **Cross-Source Verification Engine**, an explainable **Fraud-Risk Assessor**, a deterministic **Final Claim Verdict Engine**, and automated **ReportLab PDF Dossier & Receipt generation**.

Instead of relying solely on manual inspection of disconnected claim forms, repair invoices, policy schedules, accident descriptions, and vehicle photographs, ClaimSense AI extracts structured fields across every submitted artifact, detects visible exterior vehicle damage with a CarDD-4000 trained **YOLOv8s** model, evaluates narrative consistency, flags corroborations or contradictions, computes an explainable fraud-risk score (`0–100`), renders a deterministic three-way recommendation (**`ACCEPTED`**, **`NOT_ACCEPTED`**, or **`MANUAL_REVIEW`**), and freezes immutable multi-page PDF verification dossiers.

> **Important Scope Notice:** ClaimSense AI is an **academic decision-support and engineering system**. Its cross-source verification findings, fraud-risk indicators, and final claim verdicts assist human assessors and do **not** constitute legally binding claim adjudication or definitive proof of fraud.

---

## 2. System Architecture

The consolidated `main` branch unifies the **EXP-04 CarDD-4000 `YOLOv8s` computer vision pipeline**, **Phase 11 production security & WSGI hardening**, **Phase 12 asynchronous task orchestration**, **Fraud Risk Assessment**, **Final Claim Verdict reconciliation**, and **immutable PDF snapshot reporting**:

```mermaid
flowchart TB
    UI["Frontend SPA<br/>(frontend/index.html, app.js, style.css, EN/HI)"]
    API["Flask App Factory & WSGI<br/>(backend/app.py, wsgi.py, CSRF, Rate Limits, CORS)"]
    Routes["API Blueprints (/api/*)<br/>(auth_bp, claims_bp, health_bp)"]
    Queue["Task Orchestration (Single-Process --workers 1)<br/>(TaskManager: ThreadedTaskBroker / SQLite / Redis + run_worker.py)"]

    subgraph Engines["Multi-Modal Intelligence & Decision Pipeline"]
        OCR["1. Document Intelligence & OCR<br/>PyMuPDF, python-docx, Tesseract, Validators"]
        CV["2. Vehicle Damage CV<br/>YOLOv8s-CarDD (models/cardd4000/yolov8s_best.pt)<br/>+ Synthetic Image Authenticity Gate"]
        NLP["3. Deterministic Narrative NLP<br/>Entity, Event, Chronology & Damage Extractors"]
        Verif["4. Cross-Source Verification Engine<br/>Normalizer, Comparators, Rules & Scoring"]
        Risk["5. Fraud Risk Assessor<br/>Weighted 0-100 Score (LOW / MEDIUM / HIGH)"]
        Verdict["6. Final Claim Verdict Engine<br/>ACCEPTED | NOT_ACCEPTED | MANUAL_REVIEW"]
    end

    Storage["SQLite WAL Database (SQLAlchemy)<br/>Claims, Evidence, Extractions, Findings, ProcessingTask, Report Snapshots"]
    PDF["ReportLab PDF Engine (backend/services/receipt.py)<br/>Claim Receipt PDF + Multi-Page Verification Dossier"]

    UI --> API --> Routes
    Routes --> Queue
    Routes --> Storage
    Queue --> Engines
    OCR --> Verif
    CV --> Verif
    NLP --> Verif
    Verif --> Risk --> Verdict
    Engines --> Storage --> PDF
```

---

## 3. Core Feature Modules

| Module | Package / Entry Point | Responsibility |
|---|---|---|
| **Authentication & Security** | [backend/routes/auth.py](backend/routes/auth.py), [backend/extensions.py](backend/extensions.py) | Session auth, PBKDF2 password hashing, CSRF token validation (JSON/header/cookie), Flask-Limiter brute-force throttling, strict CORS origins, correlation IDs (`X-Request-ID`), non-default `SECRET_KEY` production enforcement. |
| **Claim Intake & Lifecycle** | [backend/routes/claims.py](backend/routes/claims.py), [backend/database/models.py](backend/database/models.py) | Multi-file claim submission (`policy_document`, `claim_form`, `invoice`, `vehicle_photo`, narrative), ownership checks, evidence replacement (`POST /replace-image`), retry with stale-verdict invalidation (`POST /retry-task`). |
| **Document Intelligence (OCR)** | [backend/services/ocr/](backend/services/ocr/) | Native PDF text extraction (`PyMuPDF`), `.docx` parsing (`python-docx`), image preprocessing + scanned PDF OCR (`pytesseract` + OpenCV/Pillow), regex/heuristic insurance field extraction & validation. |
| **Vehicle Damage Computer Vision** | [backend/services/vision/](backend/services/vision/) | Active **YOLOv8s-CarDD (EXP-04)** 6-class damage detection (`imgsz=640`, scalar runtime default `conf=0.15`, `iou=0.45`), synthetic/non-photographic image authenticity screening, annotated bounding-box image rendering. |
| **Deterministic Narrative NLP** | [backend/services/nlp/](backend/services/nlp/) | Rule- and pattern-based extraction of accident entities, damaged parts/damage types, incident type classification, temporal event chronology, and self-consistency flags. |
| **Cross-Source Verification** | [backend/services/verification/](backend/services/verification/) | Cross-checks policy number, dates, claimant/vehicle identity, coverage validity, repair/claim amounts, and narrative vs CV damage findings; outputs consistency score and evidence coverage percentage. |
| **Fraud Risk Assessment** | [backend/services/risk/assessor.py](backend/services/risk/assessor.py) | Explainable `0.0–100.0` weighted risk score and `LOW` / `MEDIUM` / `HIGH` band from mismatches, potential discrepancies, visual omissions, synthetic-image flags, and ambiguity indicators. |
| **Final Claim Verdict Engine** | [backend/services/verification/verdict.py](backend/services/verification/verdict.py) | Deterministic three-way adjudication recommendation (`ACCEPTED`, `NOT_ACCEPTED`, `MANUAL_REVIEW`), persisted on `Claim` and served identically across API, UI, PDF dossier, and receipt. |
| **PDF Dossier & Snapshots** | [backend/services/receipt.py](backend/services/receipt.py) | Multi-page verification audit PDF (`Config.REPORTS_FOLDER`) reading evidence photos from `Config.UPLOAD_FOLDER`, immutable `Report` snapshots with freshness invalidation (`SUPERSEDED` on new evidence/analysis), plus instant Claim Receipt PDF. |
| **Async Orchestration & Health** | [backend/services/queue/manager.py](backend/services/queue/manager.py), [backend/routes/health.py](backend/routes/health.py) | Single-process `TaskManager` (`ThreadedTaskBroker` / SQLite / Redis), worker runner (`scripts/run_worker.py`), stale-task recovery, liveness/readiness/metrics endpoints. |

---

## 4. End-to-End Claim Workflow

1. **Authenticate:** User signs up or logs in via `/api/auth/signup` and `/api/auth/login` (with CSRF protection enabled outside test mode).
2. **Submit Claim Package (`POST /api/claims`):** Uploads the required documentary artifacts (**Policy Schedule**, **Claim Form**, **Repair Invoice / Estimate**), **Vehicle Photograph(s)**, and accident narrative.
   - When `ASYNC_PROCESSING_ENABLED=false` (default local mode), processing runs synchronously or on demand; when enabled, `TaskManager` enqueues the pipeline (`ProcessingTask`) and exposes progress on `GET /api/claims/<claim_id>/status`.
3. **Document OCR Extraction:** Extracts and structures fields (policy number, coverage dates, accident date, vehicle registration, claimant name, repair estimate/amount, damage mentions) into normalized DB records.
4. **Vehicle Damage Vision (`YOLOv8s-CarDD`):** Screens the uploaded photo for authenticity/synthetic traits; if valid, runs YOLOv8s inference and writes damage findings + annotated bounding-box overlays. Replacing the photo (`POST /api/claims/<claim_id>/replace-image` or `/images`) invalidates prior stale verdicts and supersedes old report snapshots.
5. **Narrative NLP & Chronology (`POST /api/claims/<claim_id>/analyze-description`):** Parses entities, damage terms, event timeline, and internal narrative consistency.
6. **Cross-Source Verification (`POST /api/claims/<claim_id>/verify-cross-source`):** Compares documentary fields, repair costs, dates, and CV-detected vs narrative-described damages.
7. **Risk Scoring & Final Claim Verdict (`GET/POST /api/claims/<claim_id>/verdict`):**
   - Ordinary `POST /verdict` defaults to **`force=False`** (returns existing current verdict if evidence has not changed; pass `{"force": true}` to force re-evaluation).
8. **Report Snapshot & PDF Export:**
   - `POST /api/claims/<claim_id>/freeze-report` saves an immutable PDF dossier to `Config.REPORTS_FOLDER`.
   - `GET /api/claims/<claim_id>/document-report` (alias `/report`) serves or generates the latest non-stale PDF dossier; stale snapshots created before newer uploads, vision runs, or NLP analyses are automatically refreshed/superseded.
   - `GET /api/claims/<claim_id>/receipt` generates an instant Claim Submission Receipt PDF.

---

## 5. Multi-Modal Pipelines (OCR, NLP & Computer Vision)

### 5.1 Document Intelligence (OCR)

Implemented in [backend/services/ocr/](backend/services/ocr/):
- **PDF & Office Support:** Digital PDF extraction via `PyMuPDF` (`fitz`), fallback page rendering + OCR for scanned PDFs (`scanned_pdf_processor.py`), Word `.docx` table/paragraph extraction (`python-docx`), and image preprocessing (grayscale, thresholding, deskew/contrast helpers) before **Tesseract OCR** (`pytesseract`).
- **Validation & Security:** Filename sanitization, magic-byte / MIME verification, upload size cap (`MAX_CONTENT_LENGTH=16MB`), and graceful capture of extraction failures into structured `extraction_error` records rather than silent skips.

### 5.2 Narrative NLP & Chronology

Implemented in [backend/services/nlp/](backend/services/nlp/):
- **Deterministic Rule-Based Design:** Uses curated regex extractors, domain lexicons, and temporal rules (`entity_extractor.py`, `event_extractor.py`, `chronology.py`, `damage_extractor.py`, `classifier.py`, `consistency.py`) rather than an external generative LLM.
- **Outputs:** Extracted vehicle/location/monetary entities, accident event sequence, chronological order checks, claim category classification, normalized narrative damage terms, and self-consistency checks. (`LLM_PROVIDER=mock` in `.env.example` remains a non-live configuration placeholder.)

### 5.3 Vehicle Damage Computer Vision

Implemented in [backend/services/vision/](backend/services/vision/):
- **Active Model:** `models/cardd4000/yolov8s_best.pt` (**YOLOv8s-CarDD / EXP-04**), trained for 100 epochs on the complete **CarDD-4000** training split (`2,816` train / `810` val images; `374` test images held untouched for final benchmark evaluation).
- **Six CarDD Damage Classes (Exact Mapping):**
  `0: dent` · `1: scratch` · `2: crack` · `3: glass shatter` · `4: lamp broken` · `5: tire flat`
- **Inference & Threshold Policy:**
  - `imgsz = 640`, default scalar confidence threshold `conf = 0.15`, NMS IoU threshold `iou = 0.45`.
  - Default runtime device is CPU (`DAMAGE_MODEL_DEVICE=cpu`) for broad laptop/CI portability, with seamless CUDA override (`DAMAGE_MODEL_DEVICE=0`) when NVIDIA GPU is available.
  - Per-class threshold resolution (`_resolve_conf_thresholds()` from Phase 9.20 research) remains preserved in [damage_detector.py](backend/services/vision/damage_detector.py) for opt-in dictionary/research configuration, while active EXP-04 production inference preserves the validated scalar thresholds (`0.15` / `0.45`).

---

## 6. Cross-Source Verification, Fraud Risk & Final Verdict

### 6.1 Cross-Source Verification Engine

Implemented in [backend/services/verification/](backend/services/verification/):
- Normalizes OCR dates, monetary totals, identifiers, and damage synonyms across **Policy Schedule**, **Claim Form**, **Repair Invoice**, **Vehicle Damage CV**, and **Narrative NLP**.
- Classifies each comparison into standardized statuses including `MATCH`, `MISMATCH`, `POTENTIAL_DISCREPANCY`, `MISSING_IN_SOURCE`, `INCONCLUSIVE`, `EXTRACTION_ERROR`, `NEEDS_REVIEW`, `VISUAL_ONLY_FINDING`, and `NOT_VISUALLY_CONFIRMED`.
- Computes `consistency_score` (`0–100%`), `evidence_coverage_percentage` (`0–100%`), counts by status/severity, and assessor recommendations.

### 6.2 Explainable Fraud-Risk Assessment (`FraudRiskAssessor`)

Implemented in [backend/services/risk/assessor.py](backend/services/risk/assessor.py):
- Produces a bounded deterministic risk score (`0.0–100.0`) mapped to:
  - **`LOW`**: `< RISK_THRESHOLD_LOW` (default `30`)
  - **`MEDIUM`**: `30 <= score < RISK_THRESHOLD_MEDIUM` (default `60`)
  - **`HIGH`**: `>= 60`
- Weighted signals include confirmed critical/high/standard mismatches (`+35` / `+20` / `+12`), potential discrepancies (`+20` / `+10`), visually detected damages omitted from narrative (`+5` each, capped at `+20`), claimed damages not visually confirmed (`+5` each, capped at `+15`), synthetic/invalid photo rejection (`+25`), and missing/inconclusive comparison ambiguity (`+5` each, capped at `+15`).
- **Safety Rule:** Fraud risk informs human assessors and escalates suspicious claims to review—**it never automatically rejects a claim on risk score alone without established contradictions**.

### 6.3 Deterministic Final Claim Verdict Engine (`FinalVerdictEngine`)

Implemented in [backend/services/verification/verdict.py](backend/services/verification/verdict.py):

| Final Verdict | Deterministic Conditions |
|---|---|
| **`NOT_ACCEPTED`** | Any confirmed failed check (`STATUS_MISMATCH` or critical identity/policy failure) with `HIGH` or `CRITICAL` severity, **OR** `>= 2` confirmed failed checks. |
| **`MANUAL_REVIEW`** | Missing mandatory documents (`POLICY_DOCUMENT`, `CLAIM_FORM`, `INVOICE`), missing vehicle photo, empty OCR or incomplete Vision check, cross-source `overall_status != CONSISTENT`, `consistency_score < 80.0%`, `evidence_coverage_percentage < 70.0%`, `matched_comparisons < 3`, a single non-critical failed check, `MEDIUM`/`HIGH` fraud risk, **OR any `STATUS_POTENTIAL_DISCREPANCY` across ALL severities (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`)**. |
| **`ACCEPTED`** | Zero failed checks, zero inconclusive checks, all mandatory documents/photos/OCR/Vision prerequisites satisfied, `CONSISTENT` cross-source status, `consistency_score >= 80.0%`, `evidence_coverage_percentage >= 70.0%`, `>= 3` matched comparisons, and `LOW` fraud risk. |

> **Locked Policy Decision (`POTENTIAL_DISCREPANCY`):** Uncertain or potential discrepancies (`STATUS_POTENTIAL_DISCREPANCY`) at **every** severity (`LOW`, `MEDIUM`, `HIGH`, and `CRITICAL`) are classified as inconclusive for manual scrutiny and **always route to `MANUAL_REVIEW`**, never automatic `NOT_ACCEPTED`.

---

## 7. Active & Fallback Model Resolution Priority

Model loading is governed by [backend/config.py](backend/config.py) and `_resolve_model_path()` in [backend/services/vision/damage_detector.py](backend/services/vision/damage_detector.py).

| Priority | Source / Path | Role | SHA-256 Digest |
|---:|---|---|---|
| **1** | Explicit `candidate_path` argument | Programmatic override (tests / scripts) | — |
| **2** | `Config.DAMAGE_MODEL_PATH` (`DAMAGE_MODEL_PATH` env var) | Configured primary checkpoint (defaults to `models/cardd4000/yolov8s_best.pt`) | `691be3124f59f17e621a4f35221c16386bb96d33b4e99a058611a24231dc8003` |
| **3** | `models/cardd4000/yolov8s_best.pt` | **Active Production Model (`YOLOv8s-CarDD / EXP-04`)** | `691be3124f59f17e621a4f35221c16386bb96d33b4e99a058611a24231dc8003` |
| **4** | `models/cardd4000/yolov8n_best.pt` | **CarDD-4000 Baseline / Reference Model (`YOLOv8n-CarDD`)** | `b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e` |
| **5** | `models/phase5/best.pt` | **Legacy Phase 5 Fallback Model (`YOLOv8n`)** | `90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565` |
| **6** | `models/vehicle_damage/best.pt`, `models/phase5/last.pt`, `yolov8n.pt` | Deep legacy safety fallbacks | — |

Model identity reporting on `/api/vision/status` and `/api/health` dynamically reflects the loaded checkpoint (`YOLOv8s-CarDD` for `yolov8s_best.pt`, `YOLOv8n-CarDD` when `yolov8n_best.pt` or Phase 5 fallback is loaded), while preserving backward-compatible field schemas. Evaluation metrics served by `/api/vision/metrics` read [reports/cardd4000/exp04_evaluation_results.json](reports/cardd4000/exp04_evaluation_results.json) for `YOLOv8s-CarDD` and preserve [reports/phase5/evaluation_results.json](reports/phase5/evaluation_results.json) for legacy Phase 5 compatibility.

---

## 8. Model Benchmarks & Evaluation Provenance

### 8.1 Static Precomputed Test Benchmark (CarDD-4000 Untouched `test` Split)

All CarDD-4000 test metrics below are **static precomputed benchmark measurements** recorded in [reports/cardd4000/exp04_evaluation_results.json](reports/cardd4000/exp04_evaluation_results.json) and independently audited in [FINAL_TEST_SPLIT_AUDIT.md](FINAL_TEST_SPLIT_AUDIT.md) on the untouched **374 test images / 785 ground-truth annotations** (`imgsz=640`, `conf=0.001` for mAP, `iou=0.7`, `half=True`, NVIDIA GeForce RTX 3050 Laptop GPU 4 GB).

| Model / Role | Checkpoint | Split (Images) | Precision | Recall | F1-Score | mAP@50 | mAP@50-95 |
|---|---|---|---:|---:|---:|---:|---:|
| **Active: `YOLOv8s-CarDD` (EXP-04)** | `models/cardd4000/yolov8s_best.pt` | CarDD-4000 `test` (374) | **80.637%** | **65.506%** | **72.288%** | **71.350%** | **56.289%** |
| **Baseline / Ref: `YOLOv8n-CarDD`** | `models/cardd4000/yolov8n_best.pt` | CarDD-4000 `test` (374) | 73.413% | 63.872% | — | 69.093% | 53.637% |
| **Legacy Fallback: Phase 5 `YOLOv8n`** | `models/phase5/best.pt` | Historical CarDD-300 `test` (45) | 31.42% | 34.56% | 32.91% | 19.32% | 12.19% |

#### Per-Class Test Performance — Active `YOLOv8s-CarDD` (EXP-04)

| Class ID & Name | GT Instances | Precision | Recall | AP@50 | AP@50-95 |
|---|---:|---:|---:|---:|---:|
| `0`: `dent` | 236 | 70.751% | 52.275% | 55.857% | 31.762% |
| `1`: `scratch` | 307 | 63.131% | 49.186% | 55.067% | 30.957% |
| `2`: `crack` | 70 | 76.083% | 40.910% | 46.029% | 24.967% |
| `3`: `glass shatter` | 71 | 92.379% | 94.366% | 98.587% | 91.252% |
| `4`: `lamp broken` | 69 | 84.648% | 71.924% | 83.833% | 71.569% |
| `5`: `tire flat` | 32 | 96.832% | 84.375% | 88.725% | 87.231% |

#### Hardware Latency Scope (`YOLOv8s-CarDD`, RTX 3050 Laptop GPU 4 GB, FP16)

- **Ultralytics `val` pass (`batch=4`, `imgsz=640`):** `0.762 ms` preprocess + `7.695 ms` inference + `1.513 ms` postprocess = **`9.97 ms/image`** total.
- **Standalone `batch=1` benchmark (`conf=0.25`, `iou=0.7`, 10-image warmup across 374 test images):** mean **`41.85 ms`** (`19.45 ms` YOLO inference), median **`38.16 ms`**, P95 **`51.90 ms`**, **`23.78 FPS`**, peak CUDA memory `42.42 MiB` allocated / `60.0 MiB` reserved.

### 8.2 Historical Research & Optimization Context (Archived Provenance)

Prior research studies preserved in the repository (for academic traceability only—**not** active production configs):
- **CarDD-4000 Validation Ablations ([YOLOV8_OPTIMIZATION_PLAN.md](YOLOV8_OPTIMIZATION_PLAN.md), [EXP01_EXP02_COMPARISON.md](EXP01_EXP02_COMPARISON.md)):** Compared `YOLOv8n @ 640px` (`69.237%` val mAP@50), **EXP-01** `YOLOv8n @ 800px` (`70.060%` val mAP@50), **EXP-02** `YOLOv8n @ 800px` crack-preserving augmentation (`68.395%` val mAP@50), and **EXP-04** `YOLOv8s @ 640px` (`71.256%` val mAP@50), selecting **EXP-04** as the highest-performing model on `CarDD-4000/val` prior to its one-time final evaluation on `CarDD-4000/test`.
- **Earlier Phase 5–10 Governance Studies ([runs/ml_accuracy_program_final_report.md](runs/ml_accuracy_program_final_report.md)):** Investigated the smaller `CarDD-300` Phase 5 model (`19.32%` mAP@50) and Gate I / Gate O / Gate P candidate checkpoints before the full 4,000-image CarDD dataset training superseded them.

---

## 9. Installation, Git LFS & Configuration

### 9.1 System Prerequisites

- **Python:** 3.11+ recommended
- **Git & Git LFS:** Required to pull the binary PyTorch `.pt` model checkpoints tracked via [`.gitattributes`](.gitattributes) (`models/**/*.pt filter=lfs diff=lfs merge=lfs -text`)
- **Tesseract OCR:** Must be installed on `PATH` for OCR scanning (`tesseract --version`). On Windows, install Tesseract OCR (for example into `C:\Program Files\Tesseract-OCR\`) and ensure `tesseract.exe` is in `PATH`.

### 9.2 Clone & Download Git LFS Models

```bash
git lfs install
git clone https://github.com/anshg8252/ClaimSense-AI.git
cd ClaimSense-AI
git lfs pull
```

If you already cloned the repository and `.pt` files are small ~130-byte LFS pointers instead of multi-megabyte binaries, run:

```bash
git lfs install
git lfs pull
```

Verify the three LFS model checksums:

```powershell
# PowerShell
Get-FileHash models/cardd4000/yolov8s_best.pt, models/cardd4000/yolov8n_best.pt, models/phase5/best.pt -Algorithm SHA256
```

```bash
# Linux / macOS
sha256sum models/cardd4000/yolov8s_best.pt models/cardd4000/yolov8n_best.pt models/phase5/best.pt
```

Expected hashes:
- `models/cardd4000/yolov8s_best.pt`: `691be3124f59f17e621a4f35221c16386bb96d33b4e99a058611a24231dc8003`
- `models/cardd4000/yolov8n_best.pt`: `b70d917c3fb00fde5be53516f5adef1cc13d77edbfa3382fe15c26b5c679bd9e`
- `models/phase5/best.pt`: `90d489e46ff8521edff88d522f0feffa164ac38a53b84700594c02a69e515565`

### 9.3 Virtual Environment Setup

#### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

#### Linux / macOS (Bash)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

### 9.4 Environment Variables & Production Security

Key configuration options in [backend/config.py](backend/config.py) and [`.env.example`](.env.example):

| Variable | Default (`Config`) | Description |
|---|---|---|
| `SECRET_KEY` | Dev fallback in non-production | **Mandatory strong key (`>= 16` chars, non-default) whenever `FLASK_ENV=production` or `FLASK_DEBUG=False`** (app raises `RuntimeError` if weak/missing). |
| `FLASK_ENV` / `FLASK_DEBUG` | `development` / `True` | Set `FLASK_ENV=production` and `FLASK_DEBUG=False` for hardened WSGI serving. |
| `HOST` / `PORT` | `127.0.0.1` / `5001` | Binding address and port for WSGI runner. |
| `DATABASE_PATH` | `data/claimsense.db` | SQLite database path (WAL mode enabled by `SQLITE_WAL_MODE=true`). |
| `UPLOAD_FOLDER` / `REPORTS_FOLDER` | `uploads` / `reports` | Separated directories for uploaded claim evidence vs generated/frozen PDF reports. |
| `DAMAGE_MODEL_PATH` | `models/cardd4000/yolov8s_best.pt` | Override path to YOLO damage checkpoint. |
| `DAMAGE_MODEL_DEVICE` | `cpu` | Inference device (`cpu`, `0` / `cuda:0`). |
| `RISK_THRESHOLD_LOW` / `MEDIUM` | `30` / `60` | `FraudRiskAssessor` score boundaries for `LOW` / `MEDIUM` / `HIGH`. |
| `ASYNC_PROCESSING_ENABLED` | `false` | Enables background claim pipeline queuing (`TaskManager`). |
| `QUEUE_BROKER_TYPE` | `auto` | Queue backend: `auto`, `threaded`, `sqlite`, or `redis`. |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis broker URL when running distributed worker mode. |
| `CORS_ALLOWED_ORIGINS` | `http://127.0.0.1:5000,http://localhost:5000,...` | Explicit origin whitelist for `/api/*` requests with credentials. |

Generate a cryptographically strong `SECRET_KEY`:

```powershell
# PowerShell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

---

## 10. Running the Application

### 10.1 Recommended Local Runtime (Single-Process WSGI)

Start the application using the hardened cross-platform production launcher ([scripts/serve_production.py](scripts/serve_production.py)), which serves via **Waitress** on Windows and **Gunicorn (`--workers 1`)** on Linux/macOS:

```powershell
# Windows / Cross-platform (recommended local verification runtime)
python scripts/serve_production.py --host 127.0.0.1 --port 5001
```

Or with explicit single-worker and thread settings:

```bash
python scripts/serve_production.py --host 127.0.0.1 --port 5001 --workers 1 --threads 8
```

> **Single-Process Architecture Note (AUD-01):** `scripts/serve_production.py` defaults to `--workers 1` and explicitly rejects `--workers > 1` (`ValueError`) because `ThreadedTaskBroker` and task enqueue/recovery coordination rely on process-local locking.

Open the dashboard at: `http://127.0.0.1:5001/`

### 10.2 Development Server & Optional Standalone Worker

```bash
# Development Flask server (reload / debug governed by .env)
python backend/app.py

# Optional background worker process when using SQLite or Redis queue broker
python scripts/run_worker.py --broker auto --interval 1.0
```

Supported worker brokers (`--broker`): `auto`, `redis`, `threaded`, `sqlite`. When `--broker redis` is selected (or when `auto` resolves to Redis at startup), worker polling stays strictly isolated to Redis and never falls back silently to SQLite on transient Redis failures.

### 10.3 Docker Compose Configuration (Status: PENDING Verification)

The repository includes [Dockerfile](Dockerfile) (`--workers 1` enforced), [docker-compose.yml](docker-compose.yml) (`redis`, `app`, `worker`, `nginx`), and [deploy/nginx/](deploy/nginx/). Note that `docker-compose.yml` requires `SECRET_KEY` to be set (`${SECRET_KEY:?SECRET_KEY must be set in environment or .env}`).

- **Verification Status:** **PENDING — to be verified by teammate (Ankit)** on a Docker-enabled host. Local verification on the release Windows workstation did not have Docker CLI / Docker Desktop installed, so container startup (`docker compose up`) has not yet been executed in runtime.

---

## 11. API Endpoints Reference

All API routes are mounted under `/api` (see [backend/routes/auth.py](backend/routes/auth.py), [backend/routes/health.py](backend/routes/health.py), and [backend/routes/claims.py](backend/routes/claims.py)).

| Category | Method & Endpoint | Purpose |
|---|---|---|
| **Health** | `GET /api/health` | Basic service health check |
| | `GET /api/health/live` | Liveness probe |
| | `GET /api/health/ready` | Readiness check (DB, folders, model/queue state) |
| | `GET /api/health/metrics` | System, claim, and queue operational metrics |
| **Auth** | `GET /api/auth/csrf-token` | Fetch CSRF token for state-changing requests |
| | `POST /api/auth/signup`, `/login`, `/logout`, `GET /me` | Session-based user registration, login, logout, and identity |
| **Claims** | `POST /api/claims` | Submit claim (docs, vehicle photo, incident description) |
| | `GET /api/claims/<claim_id>` | Fetch full claim details, findings, risk & verdict |
| | `GET /api/claims/<claim_id>/extracted` | Structured OCR-extracted fields |
| | `GET /api/claims/policy/<policy_number>`, `GET /api/claims/search`, `GET /api/my-claims` | Lookup by policy number, search, or user's claims |
| **Async Tasks** | `GET /api/claims/<claim_id>/status` | Poll background processing stage and progress |
| | `POST /api/claims/<claim_id>/retry-task` | Retry failed/stale task after invalidating old verdict/snapshots |
| **Vision** | `POST /api/claims/<claim_id>/replace-image` (`/images`) | Replace uploaded vehicle photo & reset stale verdict |
| | `POST /api/claims/<claim_id>/analyze-damage` | Run `YOLOv8s-CarDD` vehicle damage inference |
| | `GET /api/claims/<claim_id>/damage-analysis`, `/damage-history`, `/annotated-image` | Current damage results, history, and annotated image |
| | `GET /api/vision/status`, `/vision/metrics`, `/model/status`, `/phase5/metrics` | Loaded model identity, device, and benchmark metrics |
| **NLP** | `POST /api/claims/<claim_id>/analyze-description` (`/analyze-nlp`) | Run deterministic narrative NLP + chronology analysis |
| | `GET /api/claims/<claim_id>/nlp-analysis`, `/nlp-entities`, `/nlp-chronology`, `/nlp-classification`, `/nlp-consistency` | Retrieve full NLP analysis or specialized views |
| **Verification & Verdict** | `POST /api/claims/<claim_id>/verify-cross-source` | Execute cross-source verification engine |
| | `GET /api/claims/<claim_id>/verification`, `/verification/findings`, `/verification/summary` | Retrieve verification findings and summary metrics |
| | `GET /api/claims/<claim_id>/verdict` | Retrieve Final Claim Verdict & Fraud Risk payload |
| | `POST /api/claims/<claim_id>/verdict` | Retrieve or re-evaluate verdict (`force=False` default; `{"force": true}` recalculates) |
| **PDF Reports** | `POST /api/claims/<claim_id>/freeze-report` | Persist immutable verification audit PDF snapshot |
| | `GET /api/claims/<claim_id>/document-report` (`/report`) | Download latest current PDF verification dossier |
| | `GET /api/claims/<claim_id>/receipt` | Download Claim Submission Receipt PDF |
| | `GET /api/claims/<claim_id>/evidence/<file_type>` | Download uploaded evidence file |

---

## 12. Multi-Page PDF Dossier & Claim Receipt

Implemented in [backend/services/receipt.py](backend/services/receipt.py):

- **Verification Audit Dossier (`/api/claims/<claim_id>/document-report` & `/freeze-report`):**
  1. **Page 1:** Claim Summary and Submission Details
  2. **Page 2:** Evidence Inventory and Vehicle Image Inspection
  3. **Page 3:** Document-Extracted Insurance Information (OCR fields)
  4. **Page 4:** Cross-Document Comparison and Source Corroboration
  5. **Page 5:** Vehicle Damage Detection Analysis (`YOLOv8s-CarDD` findings + annotated visual comparison)
  6. **Page 6:** NLP Claim Description Analysis and Event Chronology
  7. **Page 7:** Cross-Source Verification and Intelligent Claim Validation
  8. **Page 8** *(when Final Verdict exists)*: **Final Claim Verdict and Decision Summary** (`ACCEPTED` / `NOT_ACCEPTED` / `MANUAL_REVIEW`, fraud-risk score, decision reason, passed/failed/inconclusive check tables)
  9. **Final Page:** Processing Errors, Dataset Evaluation Metadata (`YOLOv8s-CarDD` static test benchmark), and Academic Decision-Support Disclaimer
- **Claim Submission Receipt (`/api/claims/<claim_id>/receipt`):** Compact single-flow receipt summarizing submitted artifacts, verification status, risk, and final verdict.
- **Path Separation (F-02 / F-05):** Evidence photos are resolved from `Config.UPLOAD_FOLDER`, while frozen PDF reports are saved inside `Config.REPORTS_FOLDER`; older snapshots are automatically marked `SUPERSEDED` whenever newer evidence, vision analyses, OCR extractions, or NLP runs arrive.

---

## 13. Testing & Fresh-Clone Verification Results

### 13.1 Running the Core Automated Suite

All automated tests run against isolated temporary SQLite databases ([tests/conftest.py](tests/conftest.py)):

```bash
pytest tests/ --ignore=tests/load -v -rs
```

### 13.2 Verified Fresh GitHub Clone Result (`main`)

Verified on a completely clean GitHub clone of `main` (with Git LFS models pulled, external large datasets absent):

```text
276 tests collected — 265 passed, 11 skipped, 0 failed, 0 errors (14 subtests passed, 1 warning)
```

- **11 Expected Clean-Clone Skips:** Tests that evaluate or verify optional local research datasets intentionally excluded from Git (`CarDD_300`, `CarDD_4000` raw test/val splits, `FUNSD`, `SROIE`) or historical local database artifacts (`backend/database/claimsense.db` KCM0 history check) skip cleanly via explicit `pytest.skip(...)` messages without hiding real regressions. Synthetic deterministic fixtures in [`tests/fixtures/`](tests/fixtures/) cover end-to-end, vision, bugfix, and reconciled verdict regression tests on clean clones.
- **Load / Concurrency Suite (Optional):** Locust scripts live under [`tests/load/`](tests/load/) and are excluded from the unit/integration run (`--ignore=tests/load`).

---

## 14. Repository Structure

```text
ClaimSense-AI/
├── backend/
│   ├── app.py                        # Flask application factory, CSRF, CORS, rate limiting
│   ├── config.py                     # Centralized environment, paths, thresholds & model defaults
│   ├── extensions.py                 # Shared CSRFProtect & Limiter extensions
│   ├── database/
│   │   ├── db.py                     # Engine, WAL mode, session context, additive schema init
│   │   └── models.py                 # User, Claim, ClaimDocument, ExtractedInfo, Damage, NLP, Verdict, Report, ProcessingTask
│   ├── routes/
│   │   ├── auth.py                   # Signup, login, logout, /me, CSRF token
│   │   ├── claims.py                 # Claim workflow, vision, NLP, cross-source, verdict, PDF, async retry/status
│   │   └── health.py                 # /api/health, /live, /ready, /metrics
│   └── services/
│       ├── ocr/                      # Tesseract, PyMuPDF, python-docx, image preprocessors, field extractors
│       ├── vision/                   # YOLOv8s/YOLOv8n detector, preprocessing, visualization, evaluation reader
│       ├── nlp/                      # Deterministic entity, event, chronology, damage & consistency analyzers
│       ├── verification/             # Cross-source normalizer, comparators, rules, scoring, FinalVerdictEngine
│       ├── risk/assessor.py          # Explainable weighted FraudRiskAssessor
│       ├── queue/manager.py          # Single-process TaskManager (Threaded / SQLite / Redis brokers)
│       ├── tasks/claim_tasks.py      # Sync/async end-to-end claim pipeline task runner
│       └── receipt.py                # ReportLab multi-page Verification Dossier + Claim Receipt PDFs
├── frontend/
│   ├── index.html                    # Claim dashboard, intake, verification, verdict & analytics UI
│   ├── app.js                        # API client, interactive verdict/findings/vision views
│   ├── style.css                     # Dashboard layout & verdict badges
│   └── translations/                 # English (en.js) & Hindi (hi.js) UI strings
├── models/
│   ├── cardd4000/
│   │   ├── yolov8s_best.pt           # Active consolidated model (EXP-04, Git LFS)
│   │   └── yolov8n_best.pt           # CarDD-4000 baseline/reference model (Git LFS)
│   └── phase5/
│       ├── best.pt                   # Legacy Phase 5 fallback model (Git LFS)
│       └── dataset.yaml              # Phase 5 6-class CarDD metadata
├── reports/
│   ├── cardd4000/
│   │   └── exp04_evaluation_results.json  # Static CarDD-4000 test benchmark (active model metrics)
│   └── phase5/
│       ├── evaluation_results.json   # Historical CarDD-300 Phase 5 metrics
│       └── evaluation_metrics.csv
├── runs/                             # Historical CarDD-300/4000 experiment logs & audit reports
├── scripts/
│   ├── serve_production.py           # Cross-platform single-worker WSGI launcher (Waitress / Gunicorn --workers 1)
│   ├── run_worker.py                 # Standalone worker loop (auto / redis / sqlite / threaded)
│   ├── backup_database.py            # SQLite online backup utility
│   ├── migrations/migrate_reports_table.py
│   └── ...                           # Dataset audit, CarDD-4000 training/benchmark & experiment scripts
├── deploy/nginx/                     # Reverse-proxy & TLS production config templates
├── tests/                            # 276 automated unit/integration/regression tests + tests/load/ Locust suite
├── .gitattributes                    # Git LFS rules for models/**/*.pt
├── .env.example                      # Environment template
├── Dockerfile                        # Hardened multi-stage container image (--workers 1)
├── docker-compose.yml                # Multi-container stack (redis, app, worker, nginx — PENDING verification)
├── wsgi.py                           # Standard WSGI entrypoint
├── requirements.txt                  # Python dependencies
├── YOLOV8_OPTIMIZATION_PLAN.md       # CarDD-4000 optimization plan
├── EXP01_EXP02_COMPARISON.md         # CarDD-4000 validation ablation study (EXP-01 & EXP-02)
├── FINAL_TEST_SPLIT_AUDIT.md         # Independent test-split verification audit
└── DEVELOPMENT_LOG.md                # Chronological engineering log
```

---

## 15. Academic Limitations & Disclaimer

1. **Thin / Subtle Surface Damage Recall:** While `YOLOv8s-CarDD` achieves `71.350%` mAP@50 overall (`98.587%` on `glass shatter`, `88.725%` on `tire flat`, `83.833%` on `lamp broken`), fine linear cracks (`46.029%` AP@50) and shallow scratches/dents (`55.067%` / `55.857%` AP@50) remain sensitive to lighting reflections and camera distance.
2. **Six-Class Taxonomy Scope:** Visual detections are strictly bounded to the 6 CarDD categories (`dent`, `scratch`, `crack`, `glass shatter`, `lamp broken`, `tire flat`); mechanical, undercarriage, and interior damage are outside visual model scope.
3. **Rule-Based NLP & OCR Quality Dependence:** Document extraction and narrative analysis rely on Tesseract OCR quality and deterministic linguistic patterns; heavily degraded scans or unusual phrasing may produce incomplete fields (`MANUAL_REVIEW` fallback).
4. **Single-Process Application Server:** Live runtime supports `--workers 1` (`ThreadedTaskBroker` concurrency isolation); multi-process scaling requires running external Redis + `scripts/run_worker.py` workers alongside single-process app safety or migrating locking outside process memory.
5. **Decision-Support Only:** ClaimSense AI outputs (`ACCEPTED`, `NOT_ACCEPTED`, `MANUAL_REVIEW`, fraud-risk score) are academic decision-support aids requiring human adjuster sign-off in real-world insurance operations.
