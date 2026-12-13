# ClaimSense AI: An Integrated Computer Vision-Based Vehicle Damage Assessment and Automated Insurance Claim Verification System

---

## 1. Title

**ClaimSense AI: An Integrated Computer Vision-Based Vehicle Damage Assessment and Automated Insurance Claim Verification System**

---

## 2. Abstract

Automated motor insurance claim triage requires synthesizing heterogeneous evidence across accident imagery, policyholder claims narratives, policy schedules, and repair invoices while enforcing strict web security, transactional durability, and fault-tolerant execution. This paper presents the architecture, security hardening, containerized deployment, and experimental evaluation of **ClaimSense AI**, a production-oriented web and asynchronous processing framework integrating fine-tuned **YOLOv8s** vehicle damage object detection (`EXP-04`) with document Optical Character Recognition (OCR), natural language processing (NLP), cross-source verification, and deterministic rule-based verdict adjudication (`ACCEPTED`, `NOT_ACCEPTED`, `MANUAL_REVIEW`).

The detection subsystem (`models/cardd4000/yolov8s_best.pt`, `11,137,922` parameters, `21.46` MB) was historically trained and evaluated on the **CarDD-4000** benchmark (`374` test images, `785` ground-truth damage annotations across six categories: *dent*, *scratch*, *crack*, *glass shatter*, *lamp broken*, and *tire flat*), achieving `0.8064` Precision, `0.6551` Recall, `0.7229` F1-Score, `0.7135` mAP@50, and `0.5629` mAP@50-95 (`41.85` ms batch-1 mean wall latency on an NVIDIA GeForce RTX 3050 in FP16), outperforming both a `CarDD-4000` `YOLOv8n` baseline (`0.6909` mAP@50) and an earlier `CarDD-300` `YOLOv8n` baseline (`0.1932` mAP@50). Because raw CarDD JPEG splits are not stored locally in the containerized distribution, fresh ground-truth accuracy re-evaluation is explicitly reported as unavailable (`BLOCKED`), while repeatable local CPU inference benchmarks (`EXP-05A`, PyTorch `2.15.0+cpu`, `640x640` input, `n=3` runs × `10` iterations) measured `103.72 ± 0.33` ms (`9.64` FPS, `+53.52` MB load RSS delta) for `EXP-04 YOLOv8s` versus `46.42 ± 3.30` ms (`21.54` FPS) for `CarDD-4000 YOLOv8n`.

Live containerized system experiments (`EXP-05B` and `EXP-05C`) over a five-service Docker Compose topology (`nginx:1.25-alpine`, single-process Flask/Gunicorn `gthread`, SQLite `WAL` with automated encrypted backups, password-protected `redis:7-alpine` with `AOF`, and a standalone non-root background worker) demonstrated `0.0%` HTTP errors across `270` readiness probes, `270` authenticated claim lookups, and `36` CSRF-protected verdict writes, peaking at `172.39 ± 8.85` req/s (`GET /api/health/ready`, `c=4`) and `104.70 ± 8.86` req/s (`GET /api/claims/<id>`, `c=2`). End-to-end asynchronous worker pipelines averaged `0.568 ± 0.015` s (`n=9` tasks), while automated container restart recovery completed in `8.243 ± 1.337` s (worker) and `11.261 ± 0.083` s (Redis). All source artifacts, statistical analyses, limitations, and reproducibility scripts are preserved separately under `research/` without modifying historical `EXP-04` assets.

---

## 3. Keywords

Vehicle Damage Detection; YOLOv8; CarDD-4000; Automated Insurance Claim Processing; Cross-Source Verification; Asynchronous Worker Architecture; Docker Security Hardening; SQLite WAL; Redis Task Queue.

---

## 4. Introduction

Manual motor insurance claim adjudication is labor-intensive, error-prone, and susceptible to inconsistencies across visual accident photographs, typed/scanned policy documents, itemized repair estimates, and written claimant incident descriptions. Modern automated workflows increasingly adopt deep object detection models—particularly variants of the You Only Look Once (YOLO) single-stage architecture (Redmon et al., 2016; Jocher et al., 2023)—to localize and classify exterior vehicular damage using public benchmarks such as the Car Damage Detection (CarDD) dataset (Wang et al., 2023).

However, translating an academic computer vision checkpoint into a dependable, inspectable software system introduces operational requirements far beyond offline mean Average Precision (mAP). A viable claim-processing platform must: (1) authenticate users securely and bind evidence strictly to authorized accounts; (2) sanitize uploaded images and PDFs against path traversal, extension spoofing, and decompression bombs prior to disk persistence; (3) offload blocking OCR and neural inference to a resilient background worker while providing responsive API feedback; (4) cross-verify visual damage predictions against textual descriptions, policy identifiers, and repair invoices under transparent, conservative decision rules; and (5) guarantee crash consistency, encrypted backups, and reproducible observability within resource-constrained environments.

**ClaimSense AI** was engineered to bridge this gap between standalone vehicle damage detection and full-stack claim verification. Rather than deploying a single-purpose vision microservice or an unprotected development server, the platform unifies multi-modal extraction, rule-based decision support (`ACCEPTED`, `NOT_ACCEPTED`, `MANUAL_REVIEW`), and a security-hardened Docker Compose stack designed for deterministic local execution and academic evaluation.

---

## 5. Problem Statement

Vehicle damage estimation research typically evaluates object detectors in isolation from transactional web APIs, document consistency engines, and operational failure modes. Conversely, lightweight college or prototype web applications frequently suffer from critical engineering gaps: small-sample overfitting (e.g., training nano-scale detectors on tiny subsets such as CarDD-300), synchronous request blocking during neural inference, weak CSRF/session enforcement behind reverse proxies, concurrent SQLite schema initialization races across web and worker containers, unauthenticated message brokers, and missing telemetry or backup recovery tests. Consequently, claims automation systems require an integrated architecture whose vision accuracy, API latency bounds, worker durability, and security posture are empirically characterized under explicit hardware and data constraints.

---

## 6. Research Objectives

The primary objectives of this study are as follows:

1. **Preserve and Document Production Vision Performance:** Characterize the historical accuracy and per-class trade-offs of the `EXP-04` `YOLOv8s-CarDD` model (`models/cardd4000/yolov8s_best.pt`) relative to `CarDD-4000` and legacy `CarDD-300` `YOLOv8n` baselines without altering immutable historical artifacts.
2. **Quantify CPU Inference Latency and Memory Footprint (`EXP-05A`):** Measure repeatable batch-1 CPU inference speed, percentile bounds, parameter size, and process RSS delta across all three local checkpoints in an active container-compatible software stack.
3. **Evaluate Live Containerized API Scalability (`EXP-05B`):** Measure latency distributions (`p50`, `p95`, `p99`), throughput, and error rates across concurrency levels (`c = 1, 2, 4`) within the documented single-process Flask/Gunicorn and SQLite WAL architecture.
4. **Benchmark Asynchronous Worker Execution and Recovery (`EXP-05C`):** Quantify queue waiting time, task execution latency, end-to-end report generation, container resource footprints, and recovery behavior under controlled worker and Redis restarts.
5. **Deliver Reproducible Open-Audit Documentation:** Enforce strict data provenance, preserve SHA-256 model/report integrity, automate figure/table regeneration, and report blocking dependencies (missing local image splits and CPU-only PyTorch runtime) without fabrication.

---

## 7. Related Work

Vision-based exterior vehicle damage assessment has historically been constrained by proprietary insurance imagery until the introduction of **CarDD** by Wang et al. (2023), which curated 4,000 high-resolution annotated vehicle damage images spanning six standardized damage categories (*dent*, *scratch*, *crack*, *glass shatter*, *lamp broken*, and *tire flat*) with duplicate filtering and multi-task labels. Object detection architectures evolved from two-stage region-proposal detectors toward real-time single-stage regression frameworks initiated by **YOLO** (Redmon et al., 2016) and refined in **Ultralytics YOLOv8** (Jocher et al., 2023), which decouples classification and box regression heads for favorable accuracy-latency trade-offs.

For heterogeneous insurance evidence, document intelligence relies on optical character recognition engines such as **Tesseract OCR** (Smith, 2007) combined with PDF text extraction to normalize unstructured policy schedules and invoices. On the systems engineering side, single-node embedded relational durability is commonly achieved through **SQLite Write-Ahead Logging (WAL)** (SQLite Consortium), allowing concurrent readers alongside serialized writers without external database servers, paired with **Redis** in-memory queues (`redis:7-alpine`) and WSGI reverse proxying via **Nginx** and **Gunicorn**.

---

## 8. Research Gap

While existing studies examine YOLO variants on vehicle damage datasets independently, fewer works empirically evaluate an *end-to-end containerized claims pipeline* combining CarDD-trained YOLOv8 detection, OCR extraction, deterministic cross-source claim verification, web security controls (`ProxyFix`, CSRF, pixel-bomb sanitization), SQLite WAL schema coordination, Redis authentication, and automated service restart recovery under repeatable statistical measurement. Moreover, clear separation between GPU benchmark results recorded during model training and actual CPU-bound container runtime characteristics is often omitted in academic prototypes. ClaimSense AI addresses both gaps directly.

---

## 9. Proposed System Architecture

ClaimSense AI adopts a five-service Docker Compose topology routed through a single public edge port (`127.0.0.1:80` locally) over an isolated internal bridge network (`claimsense-net`):

1. **`nginx` (`nginx:1.25-alpine`, `claimsense-nginx`):** Reverse proxy enforcing a `16M` `client_max_body_size` cap, blocking hidden dotfiles, serving static assets (`style.css`, `app.js`, `monitoring.html`, `/translations/`), forwarding client IP/protocol headers (`X-Forwarded-For`, `X-Forwarded-Proto`, `X-Forwarded-Host`), hiding server banners (`X-Powered-By`, `Server`), and aligning proxy timeouts (`300s`) with background task bounds.
2. **`app` (`claimsense-ai-app`, `claimsense-app`):** Single-process Flask `3.1.3` + Gunicorn (`gthread`, `--workers 1 --threads 2`) backend guarded by Werkzeug `ProxyFix`, Flask-WTF CSRF tokens, Flask-Limiter rate limits, SQLAlchemy ORM over SQLite WAL (`/app/data/claimsense.db`), and ReportLab PDF audit report generation.
3. **`worker` (`claimsense-ai-worker`, `claimsense-worker`):** Non-root background consumer (`claimsense`, `--strict-redis --skip-schema-init`) executing asynchronous claim pipelines (`Document Extraction -> Damage Detection -> NLP & Risk Analysis -> Cross-Source Verification & Verdict`), strictly gated on `app` (`service_healthy`) and `redis` (`service_healthy`) startup dependencies to eliminate simultaneous SQLite schema-migration races.
4. **`redis` (`redis:7-alpine`, `claimsense-redis`):** Password-authenticated task queue and rate-limit store (`--requirepass`, `--appendonly yes --appendfsync everysec`), unexposed to the host network and probed via authenticated `redis-cli` healthchecks.
5. **`backup` (`claimsense-ai-backup`, `claimsense-backup`):** Automated non-root scheduler executing SQLite Online Backup API snapshots with SHA-256 checksums, optional AES-256-GCM authenticated encryption (PBKDF2-HMAC-SHA256 key derivation), and retention pruning against shared persistent volumes (`/app/backups`).

![Container RAM and CPU Footprint](../plots/fig6_container_resource_profile.png)

---

## 10. Methodology

The system methodology comprises four coupled stages:

1. **Secure Intake & Evidence Validation:** Authenticated users submit multipart requests containing mandatory metadata (`claimant_name`, `policy_number`, `vehicle_number`, `accident_date`, `claim_description`) alongside four files (`policy_document`, `claim_form`, `invoice_document`, `vehicle_image`). Prior to disk writes, validators inspect extensions, non-zero byte counts, magic-byte signatures (`%PDF`, JPEG `\xff\xd8\xff`, PNG `\x89PNG`, DOCX `PK\x03\x04`), content bounds (`16` MB), and Pillow image dimensions (`DEFAULT_MAX_IMAGE_PIXELS = 25,000,000`) to prevent decompression bombs.
2. **Asynchronous Orchestration:** When asynchronous mode is active (`202 Accepted`), the API persists immutable submission metadata in SQLite, pushes a task payload into Redis (with deduplication/retry metadata in `ProcessingTask`), and returns `/api/claims/<claim_id>/status` for stage tracking.
3. **Multi-Modal Feature Extraction:** The background worker extracts fields from uploaded PDFs/images (OCR/text parsing via PyMuPDF and Tesseract fallback), runs `VehicleDamageDetector` (`YOLOv8s-CarDD EXP-04`, with OpenCV fallback strictly on unavailability), analyzes claim descriptions for temporal/entity/consistency features, and computes fraud-risk heuristics.
4. **Deterministic Adjudication & Reporting:** The verification engine compares extracted document fields against user inputs and visually detected damage classes/spatial zones, then renders a auditable JSON verdict and downloadable ReportLab PDF (`GET /api/claims/<claim_id>/report`).

---

## 11. Dataset Description

ClaimSense AI relies on artifacts associated with the **CarDD** dataset family (Wang et al., 2023):

- **CarDD-4000 (`EXP-04` Production Training & Evaluation Corpus):** `4,000` annotated vehicle damage photographs split across `2,816` training, `810` validation, and `374` test images (`785` ground-truth bounding-box instances across `6` classes: *dent* [236], *scratch* [307], *crack* [70], *glass shatter* [71], *lamp broken* [69], and *tire flat* [32]).
- **CarDD-300 (`Phase 5` Legacy Subset):** A `300`-image early subset containing `45` test images, retained in the repository as `datasets/CarDD_300/test/labels/` (`300` `.txt` label files) and manifest spreadsheets.
- **Repository Availability Disclosure (`research/inventory/RESEARCH_INVENTORY.md`):** Raw `.jpg`/`.png` CarDD image files (`CarDD-4000` and `CarDD-300`) are excluded from version control (`.gitignore`) due to storage and licensing boundaries (`0` local image files found across all `4` directories under `datasets/`). Consequently, historical accuracy tables reflect immutable JSON benchmark logs recorded at evaluation time, whereas fresh Phase 5 benchmarks focus on local checkpoint CPU latency/memory (`EXP-05A`) and live system/worker execution (`EXP-05B`, `EXP-05C`).

---

## 12. YOLOv8s Model Configuration

The authoritative production checkpoint is **`models/cardd4000/yolov8s_best.pt`** (`22,505,450` bytes = `21.46` MB, SHA-256 prefix `691BE312...DC8003`, `11,137,922` parameters across `225` / PyTorch modules reported by Ultralytics `8.4.235`). Key inference configuration parameters preserved across production (`backend/config.py`, `backend/services/vision/damage_detector.py`, and `EXP-04`):

- **Input resolution:** `640 × 640` RGB (`imgsz=640`).
- **Detection thresholds:** Production confidence threshold `conf = 0.15` (evaluated at `conf=0.25, iou=0.7` in standalone `batch1_latency_metrics`, and `conf=0.15, iou=0.45` in standard application inference).
- **Singleton & Class Guard:** `VehicleDamageDetector.get_production_singleton()` strictly locks the checkpoint identity and validates `{0: 'dent', 1: 'scratch', 2: 'crack', 3: 'glass shatter', 4: 'lamp broken', 5: 'tire flat'}` before enabling neural predictions.
- **Comparative Local Checkpoints:** `models/cardd4000/yolov8n_best.pt` (`6.19` MB, `3,139,218` parameters, SHA-256 `B70D917C...BD9E`) and legacy `models/phase5/best.pt` (`6.17` MB, `3,139,218` parameters, SHA-256 `90D489E4...5565`).

---

## 13. Claim Verification Workflow

Decision synthesis in `backend/services/verification/verdict.py` implements conservative, explainable rules rather than opaque black-box scoring:

1. **Verdict Categories:** Every evaluated claim resolves deterministically to **`ACCEPTED`**, **`NOT_ACCEPTED`**, or **`MANUAL_REVIEW`**.
2. **Non-Rejection Safety Rule:** High fraud-risk scores alone never trigger `NOT_ACCEPTED` without verified evidentiary failures; conversely, low fraud-risk scores never grant `ACCEPTED` when mandatory documents (`POLICY_DOCUMENT`, `CLAIM_FORM`, `INVOICE`), critical identity fields (`policy number`, `policy coverage validity`, `vehicle registration`, `claimant name`, `accident date`, `claim amount`), or consistency checks are incomplete.
3. **Conservative Escalation:** All uncertain or potential cross-source discrepancies (`STATUS_POTENTIAL_DISCREPANCY` across low, medium, high, and critical severities), missing OCR extractions, or inconclusive findings route strictly to **`MANUAL_REVIEW`**—as empirically observed in our `EXP-05C` synthetic claim trial (`final_verdict = MANUAL_REVIEW`) where synthetic vector images triggered conservative human-in-the-loop fallback.

---

## 14. Experimental Setup

All Phase 5 and Phase 6 experiments were executed on **December 13, 2026 (UTC)** with random seed `42` inside `ClaimSense-AI/`:

- **Host Hardware & OS:** Windows 11 (`Windows-10-10.0.26300-SP0`), `12` logical AMD64 CPU cores (`AuthenticAMD Family 25 Model 124 Stepping 0`), `15.23` GB system RAM, `12.57` GB free host disk at inventory time.
- **Accelerator Limitation:** Although `nvidia-smi` identifies an `NVIDIA GeForce RTX 2050` (`4096` MiB VRAM, Driver `610.91`), the local Python `3.11.9` runtime contains CPU-only PyTorch (`torch 2.15.0+cpu`, `torch.cuda.is_available() == False`), matching the CPU container runtime (`DAMAGE_MODEL_DEVICE=cpu`).
- **Software Versions:** Python `3.11.9`, Ultralytics `8.4.235`, OpenCV `5.1.0`, Flask `3.1.3`, SQLAlchemy `2.1.10`, Redis-py `5.3.1`, Docker Engine with WSL2 backend running `nginx:1.25-alpine` and `redis:7-alpine`.
- **Statistical Protocol:** All repeated experiments used unmeasured warm-up iterations (`2` warm-ups for `EXP-05A`; `5` requests per workload for `EXP-05B`; `1` full async claim for `EXP-05C`) followed by `n = 3` independent runs/trials summarized as **mean ± sample standard deviation** (`ddof = 1`) and two-tailed **95% Student's t confidence intervals** (`t_{0.975, df=2} = 4.3027`), paired with pooled empirical percentiles (`p50`, `p95`, `p99`). Direct loopback requests to `http://127.0.0.1` explicitly bypassed host HTTP proxies (`ProxyHandler({})`).

---

## 15. Evaluation Metrics

Evaluation combines standard object detection metrics (historical `EXP-04` and Phase 5 JSON baselines) with fresh systems engineering metrics:

- **Detection Effectiveness (Historical):** Precision, Recall, F1-Score, `mAP@50` (IoU = `0.50`), and `mAP@50-95` (IoU averaged across `0.50:0.05:0.95`), stratified per class and weighted by ground-truth instance count.
- **Model Efficiency (`EXP-05A`):** Checkpoint disk size (MB), parameter count, batch-1 CPU wall latency (`mean`, `std`, `95% CI`, `p50`, `p95`, `p99`), throughput (FPS), and process RSS load delta (MB).
- **HTTP API Performance (`EXP-05B`):** Per-endpoint HTTP status success/error counts, timeouts, latency percentiles (`p50`, `p95`, `p99`), and throughput (`req/s`) across concurrency `c ∈ {1, 2, 4}`.
- **Asynchronous Reliability & Resources (`EXP-05C`):** Queue wait latency, worker task execution duration, end-to-end completion latency, task completion/failure/retry counts, container RAM/CPU snapshots, SQLite DB/WAL byte footprint, Redis `used_memory_mb`, and service restart-to-healthy recovery latency (`s`).

---

## 16. Experimental Results

### 16.1 Historical Detection Benchmarks (Immutable EXP-04 & Phase 5 Baselines)

**Table 1** compares the immutable historical evaluations preserved in `reports/cardd4000/exp04_evaluation_results.json` and `reports/phase5/evaluation_results.json`.

| Experiment / Model | Dataset Split (Test N) | Precision | Recall | F1-Score | mAP@50 | mAP@50-95 | Reported Batch-1 Latency (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Phase 5 Legacy (YOLOv8n) | CarDD-300 (45) | 0.3142 | 0.3456 | 0.3291 | 0.1932 | 0.1219 | 47.93 (CPU) |
| CarDD-4000 Baseline (YOLOv8n) | CarDD-4000 (374) | 0.7341 | 0.6387 | 0.6831 (derived) | 0.6909 | 0.5364 | Not recorded in JSON |
| **EXP-04 Production (YOLOv8s)** | **CarDD-4000 (374)** | **0.8064** | **0.6551** | **0.7229** | **0.7135** | **0.5629** | **41.85 (RTX 3050 FP16)** |

![Historical Model Accuracy Comparison](../plots/fig1_historical_model_comparison.png)

Across the `785` ground-truth annotations in `CarDD-4000` (**Table 2**), `EXP-04` achieved highest detection accuracy on structurally distinctive damage classes—`glass shatter` (`mAP@50 = 0.9859`), `tire flat` (`mAP@50 = 0.8872`), and `lamp broken` (`mAP@50 = 0.8383`)—while finer surface defects (`dent`, `scratch`, `crack`) exhibited lower recall (`0.4091–0.5228`). Note that raw per-image confusion matrix TP/FP/FN cell counts are not stored in `exp04_evaluation_results.json` and cannot be reconstructed locally without raw test images.

| Damage Class | GT Instances | Precision | Recall | mAP@50 | mAP@50-95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| dent | 236 | 0.7075 | 0.5228 | 0.5586 | 0.3176 |
| scratch | 307 | 0.6313 | 0.4919 | 0.5507 | 0.3096 |
| crack | 70 | 0.7608 | 0.4091 | 0.4603 | 0.2497 |
| glass shatter | 71 | 0.9238 | 0.9437 | 0.9859 | 0.9125 |
| lamp broken | 69 | 0.8465 | 0.7192 | 0.8383 | 0.7157 |
| tire flat | 32 | 0.9683 | 0.8438 | 0.8872 | 0.8723 |

![EXP-04 Per-Class Metrics](../plots/fig2_exp04_per_class_metrics.png)

### 16.2 Live CPU Model Inference Latency & Memory Footprint (`EXP-05A`)

Measured under PyTorch `2.15.0+cpu` on `640 × 640` inputs across `3` repeated runs of `10` iterations (`n = 30` total per checkpoint, **Table 3**), `EXP-04 YOLOv8s` exhibits deterministic CPU inference at `103.72 ± 0.33` ms (`9.64` FPS), approximately `2.23×` slower than `CarDD-4000 YOLOv8n` (`46.42 ± 3.30` ms, `21.54` FPS) and `2.48×` slower than historical RTX 3050 GPU FP16 latency (`41.85` ms), reflecting its `3.55×` parameter increase (`11.14M` vs `3.14M`).

| Checkpoint | Params | Size (MB) | Run Mean ± Std (ms) | 95% Student-t CI (ms) | Pooled p50 / p95 / p99 (ms) | FPS | RSS Delta (MB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EXP-04 YOLOv8s | 11,137,922 | 21.46 | 103.72 ± 0.33 | [102.88, 104.55] | 103.91 / 107.71 / 108.19 | 9.64 | 53.52 |
| CarDD-4000 YOLOv8n | 3,139,218 | 6.19 | 46.42 ± 3.30 | [38.22, 54.62] | 44.81 / 58.89 / 73.60 | 21.54 | 6.58 |
| Phase 5 YOLOv8n | 3,139,218 | 6.17 | 43.90 ± 2.17 | [38.50, 49.30] | 42.82 / 48.96 / 64.30 | 22.78 | 0.50 |

![CPU Model Inference Latency and Footprint](../plots/fig3_model_latency_footprint.png)

### 16.3 Live Docker API Latency & Throughput (`EXP-05B`)

Across `576` measured requests (`270` readiness checks, `270` authenticated claim lookups, and `36` CSRF-protected verdict writes) routed through Nginx -> Gunicorn (`gthread`, `1` worker, `2` threads) -> SQLite WAL (**Table 4**), **0 HTTP errors** and **0 timeouts** occurred:

| Endpoint | Concurrency (`c`) | Success / Total | Mean ± Std (ms) | 95% t-CI Mean (ms) | p50 / p95 / p99 (ms) | Throughput Mean ± Std (req/s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `GET /api/health/ready` | 1 | 90 / 90 (0.0% err) | 8.68 ± 0.36 | [7.79, 9.57] | 5.74 / 24.08 / 27.21 | 109.44 ± 4.23 |
| `GET /api/health/ready` | 2 | 90 / 90 (0.0% err) | 11.79 ± 1.79 | [7.33, 16.24] | 8.39 / 30.18 / 33.23 | 163.81 ± 27.83 |
| `GET /api/health/ready` | 4 | 90 / 90 (0.0% err) | 20.76 ± 1.32 | [17.48, 24.05] | 21.12 / 37.62 / 45.02 | 172.39 ± 8.85 |
| `GET /api/claims/<id>` | 1 | 90 / 90 (0.0% err) | 15.58 ± 3.55 | [6.77, 24.39] | 10.43 / 34.31 / 34.92 | 64.26 ± 15.22 |
| `GET /api/claims/<id>` | 2 | 90 / 90 (0.0% err) | 18.30 ± 1.12 | [15.52, 21.07] | 16.67 / 33.77 / 39.60 | 104.70 ± 8.86 |
| `GET /api/claims/<id>` | 4 | 90 / 90 (0.0% err) | 43.53 ± 1.20 | [40.55, 46.50] | 43.75 / 63.59 / 71.95 | 88.50 ± 1.59 |
| `POST /api/claims/<id>/verdict` | 1 | 18 / 18 (0.0% err) | 26.72 ± 2.60 | [20.26, 33.18] | 22.29 / 43.66 / 44.22 | 36.64 ± 3.61 |
| `POST /api/claims/<id>/verdict` | 2 | 18 / 18 (0.0% err) | 44.00 ± 3.68 | [34.86, 53.15] | 45.48 / 59.06 / 70.27 | 42.99 ± 2.28 |

![API Latency Percentiles and Throughput](../plots/fig4_api_latency_throughput.png)

### 16.4 Background Worker Pipeline, Restart Recovery & Resource Profile (`EXP-05C`)

All `9` measured asynchronous tasks (`3` batches × `3` claims) completed successfully (`9/9`, `0` failures, `0` retries; **Table 5**), followed by verified PDF report retrieval (`HTTP 200`, valid `%PDF` header) and conservative `MANUAL_REVIEW` verdict generation:

| Metric / Operation | Sample Size (`n`) | Mean ± Std (s) | 95% Student-t CI (s) | Min / Max (s) |
| --- | --- | ---: | ---: | ---: |
| Async Queue Wait (`Submit -> Start`) | 9 tasks (3 runs) | 0.024 ± 0.008 | [0.004, 0.044] | 0.008 / 0.036 |
| Worker Execution (`OCR + YOLO + Verify`) | 9 tasks (3 runs) | 0.519 ± 0.005 | [0.506, 0.533] | 0.509 / 0.535 |
| End-to-End Claim Pipeline Time | 9 tasks (3 runs) | 0.568 ± 0.015 | [0.531, 0.605] | 0.536 / 0.594 |
| Worker Restart -> Healthy Recovery | 3 trials | 8.243 ± 1.337 | [4.921, 11.565] | 7.421 / 9.786 |
| Redis Restart -> Healthy + API Ready | 3 trials | 11.261 ± 0.083 | [11.056, 11.466] | 11.212 / 11.356 |

![Worker Pipeline and Restart Recovery](../plots/fig5_worker_pipeline_and_recovery.png)

Container telemetry (**Table 6**) remained well within Compose caps (`mem_limit`: `4g` for app/worker, `512m` for Redis, total active RAM across all 5 containers `< 900` MiB). Live `get_redis_metrics` inside `claimsense-app` reported `1.08` MB Redis memory (`3` connected clients), and SQLite storage on `/app/data/claimsense.db` measured `606,208` bytes (`0.58` MB) steady-state and `675,840` bytes (`0.64` MB) post-experiment (`4,165,352` bytes WAL file).

| Container | Health | Steady Mem (MiB) | Post-Recovery Mem (MiB) | Steady CPU (%) | Restart Count |
| --- | --- | ---: | ---: | ---: | ---: |
| `claimsense-app` | `healthy` | 465.2 (11.36%) | 482.3 (11.78%) | 0.04% | 0 |
| `claimsense-worker` | `healthy` | 390.8 (9.54%) | 352.2 (8.60%) | 0.34% | 0 |
| `claimsense-redis` | `healthy` | 7.6 (1.49%) | 5.5 (1.08%) | 0.72% | 0 |
| `claimsense-nginx` | `healthy` | 16.1 (6.28%) | 15.0 (5.84%) | 0.00% | 0 |
| `claimsense-backup` | `healthy` | 15.5 (6.05%) | 15.2 (5.92%) | 0.00% | 0 |

---

## 17. Result Analysis

1. **Detection Model Scaling (`CarDD-300` vs `CarDD-4000` vs `EXP-04`):** Increasing training corpus scale from `CarDD-300` to `CarDD-4000` raised `mAP@50` from `0.1932` to `0.6909` (`+0.4977`) under the identical `YOLOv8n` architecture (`3.14M` params). Upgrading to `YOLOv8s` (`11.14M` params, `EXP-04`) yielded an additional `+0.0723` Precision gain (`0.7341 -> 0.8064`) and `+0.0226` `mAP@50` (`0.6909 -> 0.7135`) at the cost of `2.23×` higher CPU inference time (`103.72` ms vs `46.42` ms).
2. **Single-Process Saturation Dynamics (`EXP-05B`):** `GET /api/claims/<id>` throughput rose `62.9%` from `c=1` (`64.26` req/s) to `c=2` (`104.70` req/s), aligning with Gunicorn's configured `--threads 2`, before dropping to `88.50` req/s (`p95 = 63.59` ms) at `c=4` due to thread queuing and Python GIL / SQLite read contention. This quantitatively confirms why multi-worker horizontal scaling requires migrating SQLite and process-local locks first.
3. **Worker & Restart Resilience (`EXP-05C`):** Mean queue wait overhead (`0.024` s) accounted for only `4.2%` of total async claim pipeline latency (`0.568` s). Notably, in all `3` interrupted-worker restart trials (`docker compose restart worker` issued immediately after `202` intake), claims either completed cleanly before shutdown signal escalation or finished cleanly upon Redis reconnect without requiring manual `/retry-task` calls, returning the container to `(healthy)` in `8.243 ± 1.337` s.

---

## 18. Discussion

The empirical evidence highlights a central engineering trade-off for academic AI systems transitioning into multi-user web applications: **model capacity vs. CPU serving budgets**. While `EXP-04` `YOLOv8s` achieves `0.8064` precision on distinct structural faults (*glass shatter*, *tire flat*, *lamp broken*), fine-grained `scratch` (`0.5507` `mAP@50`) and `crack` (`0.4603` `mAP@50`) scores remain challenging, motivating ClaimSense AI's conservative rule engine that flags ambiguous visual/textual findings as `MANUAL_REVIEW` rather than auto-rejecting claims. Furthermore, decoupling synchronous Flask HTTP handlers (`10–45` ms response times) from heavier background OCR/YOLO execution (`~0.52` s for synthetic documents, higher on dense multi-page PDFs) keeps user interactions responsive even under single-process constraints.

---

## 19. System Implementation

The implemented repository organizes components modularly across `backend/` (Flask factories, SQLAlchemy models, Redis/threaded queue managers, Tesseract/PyMuPDF OCR, OpenCV/YOLOv8 detector, NLP/fraud scoring, cross-source verification, monitoring collectors), `frontend/` (HTML/CSS/JS UI + `monitoring.html` dashboard), `scripts/` (`serve_production.py`, `run_worker.py`, `worker_healthcheck.py`, `backup_database.py`, `monitor_stack.py`), `deploy/nginx/`, and `tests/` (`tests/test_*.py` automated verification suite).

---

## 20. Security and Reliability Considerations

Phases 1–4 implemented defense-in-depth hardening verified via automated security and failure-injection tests:

- **Web & Proxy Security:** Strictly parameterized Werkzeug `ProxyFix`, HTTPS-aware `SESSION_COOKIE_SECURE` and `WTF_CSRF_SSL_STRICT`, CSRF tokens enforced across all state-changing claim routes, permanent session expiration, active-user enforcement on every endpoint, CORS origin allowlisting, and rate limiting.
- **Upload Hardening:** Multipart validation verifies extension allowlists, non-zero size, `16` MB payload cap, magic-byte file headers, path canonicalization (`sanitize_and_resolve_path`), and `25` MP Pillow pixel-bomb protection prior to persisting uploaded files.
- **Container & Data Hardening:** Services execute under non-root UIDs with `cap_drop: ALL`, `security_opt: no-new-privileges:true`, `read_only: true` root filesystems paired with bounded `tmpfs`, `10m x 5` JSON log rotation, password-authenticated `redis:7-alpine`, atomic schema initialization gated by healthchecks, SQLite `WAL` mode (`busy_timeout=15000`), and scheduled compressed/AES-256-GCM encrypted database backups with off-host sync scripts.

---

## 21. Limitations

Honest disclosure of technical and experimental boundaries is essential:

1. **Missing Raw CarDD Image Splits Locally:** Neither `CarDD-4000` (`374` test images) nor `CarDD-300` (`45` test images) JPEG images are present in this Git distribution; therefore, fresh `mAP`/confusion-matrix re-evaluation could not be executed locally, and raw TP/FP/FN confusion matrices remain absent.
2. **CPU-Only Runtime Active:** Although an `RTX 2050` GPU is physically attached to the host, local Python `3.11` runs `torch 2.15.0+cpu`, constraining local inference experiments (`EXP-05A`) to CPU execution (`~103.7` ms/frame for `YOLOv8s`).
3. **Synthetic Workload Scope (`EXP-05B`, `EXP-05C`):** Live API/worker timings reflect controlled synthetic documents and `640 × 480` JPEG inputs rather than real-world multi-page high-DPI claim scans or true adversarial claim audits; statistical validation in clinical/legal/actuarial insurer settings has not been performed.
4. **Single-Process Architecture Ceiling:** Asynchronous lock coordination and SQLite concurrency restrict `claimsense-app` to `--workers 1` (`--threads 2`). Horizontal scaling across multiple app replicas requires migrating to PostgreSQL and distributed locking.
5. **Local HTTP Deployment Context:** Without funded public cloud hosting, HTTPS/TLS certificates (Let's Encrypt) and public VPS hardening remain documented templates rather than live public endpoints.
6. **Bibliographic Verification Notice:** Two general infrastructure references in `references.md` (Paszke et al., 2019; Merkel, 2014) require manual bibliographic verification of complete volume/page/article identifiers prior to journal submission.

---

## 22. Future Work

1. **GPU-Enabled Inference Containerization:** Package CUDA-compatible PyTorch wheels and ONNX/TensorRT export benchmarks once GPU container runtime is provisioned.
2. **PostgreSQL + Multi-Replica Worker Scaling:** Replace SQLite WAL with PostgreSQL connection pooling and idempotent distributed Redis Streams/consumer groups to remove the `--workers 1` ceiling.
3. **Fine-Grained Surface Defect Augmentation:** Address lower `CarDD-4000` recall on `crack` (`0.4091`) and `scratch` (`0.4919`) using high-resolution tiling or domain-adaptive fine-tuning on real claim datasets.
4. **In-Flight Crash Simulation & Dead-Letter Recovery:** Extend worker interruption tests to forceful `SIGKILL` recovery mid-OCR and verify automated stale-task reaper recovery thresholds.
5. **Public TLS & Off-Host Object Storage:** Deploy behind managed HTTPS with automated encrypted off-host S3/R2 backup replication once cloud funding is available.

---

## 23. Conclusion

**ClaimSense AI** demonstrates how a fine-tuned computer vision model (`EXP-04` `YOLOv8s-CarDD`, `0.7135` `mAP@50`, `0.8064` Precision) can be embedded safely within a full-stack multi-modal claim verification platform featuring CSRF-protected APIs, conservative deterministic verdicts, Redis-backed asynchronous workers, SQLite WAL durability, encrypted backups, and lightweight container observability. Live containerized benchmarks verify sub-50 ms median HTTP responses (`0.0%` error rate across `576` requests), sub-second synthetic asynchronous claim processing (`0.568 ± 0.015` s), and clean automated service restart recovery (`8.24` s worker, `11.26` s Redis), establishing a transparent, reproducible engineering and academic baseline with all preservation invariants verified intact.

---

## 24. References

1. Wang, X., Li, W., & Wu, Z. (2023). CarDD: A New Dataset for Vision-Based Car Damage Detection. *IEEE Transactions on Intelligent Transportation Systems*, 24(7), 7202–7214.
2. Jocher, G., Chaurasia, A., & Qiu, J. (2023). *Ultralytics YOLOv8* [Computer software]. https://github.com/ultralytics/ultralytics
3. Redmon, J., Divvala, S., Girshick, R., & Farhadi, A. (2016). You Only Look Once: Unified, Real-Time Object Detection. *Proceedings of the IEEE Conference on Computer Vision and Pattern Recognition (CVPR)*, 779–788. https://doi.org/10.1109/CVPR.2016.91
4. Smith, R. (2007). An Overview of the Tesseract OCR Engine. *Ninth International Conference on Document Analysis and Recognition (ICDAR 2007)*, Vol. 2, 629–633. https://doi.org/10.1109/ICDAR.2007.4376991
5. Pallets Projects. *Flask Web Framework* & *Werkzeug WSGI Library*. https://flask.palletsprojects.com/ ; https://werkzeug.palletsprojects.com/
6. SQLite Consortium. *Write-Ahead Logging (WAL Mode) Technical Documentation*. https://www.sqlite.org/wal.html
7. Redis Ltd. *Redis Persistence and Authentication Documentation*. https://redis.io/docs/
8. Bayer, M. *SQLAlchemy Documentation*. https://docs.sqlalchemy.org/
9. Paszke, A., Gross, S., Massa, F., et al. (2019). PyTorch: An Imperative Style, High-Performance Deep Learning Library. *NeurIPS 2019*, Vol. 32. *[Manual Bibliographic Verification Recommended]*
10. Merkel, D. (2014). Docker: Lightweight Linux Containers for Consistent Development and Deployment. *Linux Journal*, 2014(239). *[Manual Bibliographic Verification Recommended]*
11. NGINX Inc. & Gunicorn Contributors. *NGINX Documentation* & *Gunicorn Design Documentation*. https://nginx.org/en/docs/ ; https://docs.gunicorn.org/
12. OWASP Foundation. *OWASP Application Security Verification Standard (ASVS)*. https://owasp.org/
