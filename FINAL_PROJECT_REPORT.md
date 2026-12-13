# ClaimSense AI — Final Project Completion & Reproducibility Report

- **Generated (UTC):** `2026-12-13`
- **Repository:** `ClaimSense-AI` (Branch: `main`, local working workspace — no commits/pushes performed)
- **Active Production Model Preserved:** `models/cardd4000/yolov8s_best.pt` (`EXP-04`)
- **Final Automated Test Suite (`pytest tests/ --ignore=tests/load -v -rs`):** **`300 passed, 11 skipped, 14 subtests passed, 0 failed`** (`202.96s`)

---

## 1. Status Classification Matrix

### A. Completed and Verified

1. **Production Security Hardening (Phase 1):**
   - Configured Werkzeug `ProxyFix` for trusted single Nginx reverse proxy in `backend/app.py`.
   - Enforced `SESSION_COOKIE_SECURE` / `WTF_CSRF_SSL_STRICT` alignment, permanent session lifecycle, CORS allowlisting, Flask-Limiter rate limiting, active-user DB lookups across endpoints, restricted `/api/health/metrics` & `/api/vision/status` (`HTTP 401 UNAUTHORIZED` when unauthenticated), pre-disk upload validation (`replace_claim_image`), and `25,000,000`-pixel Pillow decompression-bomb caps.
   - Verified by `tests/test_app_security_phase1.py`, `tests/test_security.py`, and `tests/test_auth.py`.

2. **Database & Queue Reliability (Phase 2):**
   - Atomic SQLite WAL (`busy_timeout=15000`) initialization gated on `app` health (`--skip-schema-init` on worker).
   - Password-authenticated `redis:7-alpine` (`--requirepass`, `--appendonly yes`) across app, worker, and Redis healthchecks.
   - Zero-downtime online SQLite backup (`scripts/backup_database.py`) with SHA-256 checksum manifests, AES-256-GCM authenticated encryption, and integrity verification (`PRAGMA integrity_check`).
   - Verified in Phase 8 live container check inside `claimsense-backup`: encrypted backup created `claimsense_20261213_003017.db.enc` (`660.03 KB`, `PASS (ok)`) and restored cleanly to `/tmp/phase8_restored.db` (`PASS (ok)`) without modifying live `/app/data/claimsense.db`.

3. **Local Production Readiness & Observability (Phases 3–4):**
   - Hardened 5-container Compose stack (`claimsense-redis`, `claimsense-app`, `claimsense-worker`, `claimsense-nginx`, `claimsense-backup`) validated via `docker compose --profile backup config -q` (`exit 0`) and live `docker compose --profile backup ps` (`5/5 Up (healthy)`).
   - Non-root execution, `cap_drop: ALL`, `no-new-privileges:true`, `read_only: true` root filesystems with bounded `tmpfs`, and `10m x 5` JSON log rotation enabled.
   - Lightweight monitoring verified via `scripts/monitor_stack.py --json` (`0` active alerts, DB `675,840` bytes + WAL `4,165,352` bytes, Redis `1.15 MB`, `0` restarts) and Nginx `http://127.0.0.1/monitoring.html` (`HTTP 200`, `12,085` bytes).

4. **Phase 5 Scientific Experiments (`research/scripts/` & `research/results/`):**
   - **`EXP-05A-MODEL-LATENCY-CPU` (`research/scripts/exp_model_eval.py`):** Measured `2` warm-up + `3 × 10` (`n=30`) CPU batch-1 (`640x640`, `torch 2.15.0+cpu`) inferences across all `3` local `.pt` checkpoints:
     - `models/cardd4000/yolov8s_best.pt`: `11,137,922` params, `21.46 MB`, **`103.72 ± 0.33 ms`** (`95% CI [102.88, 104.55]`), `p95 = 107.71 ms`, **`9.64 FPS`**, `+53.52 MB` load RSS delta.
     - `models/cardd4000/yolov8n_best.pt`: `3,139,218` params, `6.19 MB`, **`46.42 ± 3.30 ms`** (`95% CI [38.22, 54.62]`), `p95 = 58.89 ms`, **`21.54 FPS`**, `+6.58 MB` RSS delta.
     - `models/phase5/best.pt`: `3,139,218` params, `6.17 MB`, **`43.90 ± 2.17 ms`** (`95% CI [38.50, 49.30]`), `p95 = 48.96 ms`, **`22.78 FPS`**, `+0.50 MB` RSS delta.
   - **`EXP-05B-API-PERF` (`research/scripts/exp_api_perf.py`):** Executed `576` live HTTP requests across concurrency `c ∈ {1, 2, 4}` (`0.0%` HTTP errors, `0` timeouts):
     - `GET /api/health/ready`: `c=1` `109.44 ± 4.23 req/s` (`p50=5.74 ms`) -> `c=2` `163.81 ± 27.83 req/s` (`p50=8.39 ms`) -> `c=4` **`172.39 ± 8.85 req/s`** (`p50=21.12 ms`, `p95=37.62 ms`).
     - `GET /api/claims/<id>`: `c=1` `64.26 ± 15.22 req/s` (`p50=10.43 ms`) -> peaks at `c=2` **`104.70 ± 8.86 req/s`** (`p50=16.67 ms`) -> saturates at `c=4` `88.50 ± 1.59 req/s` (`p50=43.75 ms`, `p95=63.59 ms`).
     - `POST /api/claims/<id>/verdict`: `c=1` `36.64 ± 3.61 req/s` (`p50=22.29 ms`) -> `c=2` **`42.99 ± 2.28 req/s`** (`p50=45.48 ms`, `p95=59.06 ms`).
   - **`EXP-05C-WORKER-RECOVERY` (`research/scripts/exp_worker_recovery.py`):**
     - `9/9` synthetic async claim tasks completed (`0` failures, `0` retries): queue wait **`0.024 ± 0.008 s`**, worker execution **`0.519 ± 0.005 s`**, end-to-end **`0.568 ± 0.015 s`** (`95% CI [0.531, 0.605]`).
     - E2E verdict (`HTTP 200`, `MANUAL_REVIEW`) and ReportLab PDF export (`HTTP 200`, valid `%PDF` header) verified on `CLM-20261213-CAS6`.
     - Service restart recovery (`n=3` trials each): worker restart -> healthy in **`8.243 ± 1.337 s`** (`95% CI [4.921, 11.565]`); Redis restart -> healthy + `/api/health/ready` in **`11.261 ± 0.083 s`** (`95% CI [11.056, 11.466]`).

5. **Phase 6 Analysis & Visualizations (`research/analysis/analyze_and_plot.py`):**
   - Generated `6` reproducible `.csv` + `.md` statistical tables (`research/tables/` & `research/paper/tables/`) and `6` 300-DPI PNG + PDF figures (`research/plots/` & `research/paper/figures/`), regenerated cleanly in Phase 8.

6. **Phase 7 Academic Research Paper (`research/paper/`):**
   - Completed all 24 required sections in `research/paper/ClaimSense_AI_Research_Paper.md`, plus `abstract.md`, `references.md`, and compiled reproducible deliverables via `research/scripts/build_paper_docs.py`:
     - `research/paper/ClaimSense_AI_Research_Paper.docx` (`975,106` bytes, `139` paragraphs, `6` styled tables, `6` embedded figures).
     - `research/paper/ClaimSense_AI_Research_Paper.pdf` (`1,390,422` bytes, `13` pages).

---

### B. Implemented / Partially Tested

1. **Legacy Gate Scripts Compilation:** `backend/`, `research/`, and all core runtime scripts (`scripts/serve_production.py`, `scripts/run_worker.py`, `scripts/worker_healthcheck.py`, `scripts/backup_database.py`, `scripts/monitor_stack.py`) compile cleanly under Python `3.11.9` (`compile_core=0`). Three pre-existing historical gate scripts (`scripts/execute_gate_i_benchmark.py`, `scripts/execute_gate_n_experiments.py`, `scripts/execute_gate_o_benchmark.py`) contain Python 3.12+ backslash-inside-f-string syntax errors under `compileall` and were left untouched per preservation rules.
2. **Containerized Monitoring & Off-Host Backup Helpers:** Local `scripts/monitor_stack.py` and `claimsense-backup` loop run and pass integrity checks locally; `scripts/sync_backups_offhost.sh` and HTTPS/Let's Encrypt nginx templates remain ready for off-host/VPS targets once funded.
3. **Bibliographic Reference Audit (`research/paper/references.md`):** Primary dataset, YOLO, OCR, Flask, SQLite, Redis, SQLAlchemy, Nginx/Gunicorn, and OWASP references are verified, while `2` secondary infrastructure references (Paszke et al., 2019; Merkel, 2014) are explicitly tagged `[Manual Bibliographic Verification Recommended]` prior to external journal submission.

---

### C. Blocked by Missing Data or Resources

1. **Fresh Ground-Truth CarDD Re-Evaluation & Confusion Matrix Counts:**
   - **Status:** `BLOCKED / NOT AVAILABLE LOCALLY`.
   - **Cause:** Raw JPEG test images for `CarDD-4000` (`374` test images) and `CarDD-300` (`45` test images) are excluded from Git (`.gitignore`), yielding `0` image files under `datasets/`. Live test assertions in `tests/` (`11 skipped`) reflect this same boundary. Historical accuracy metrics (`0.8064` Precision, `0.6551` Recall, `0.7135` mAP@50, `0.5629` mAP@50-95) are cited strictly from immutable `reports/cardd4000/exp04_evaluation_results.json`. Raw per-image TP/FP/FN confusion matrices are not present in that JSON artifact and were not fabricated.
2. **Local GPU PyTorch Inference Benchmarking:**
   - **Status:** `BLOCKED BY CPU-ONLY WHEEL`.
   - **Cause:** Host exposes an `NVIDIA GeForce RTX 2050` (`4096 MiB`), but the active Python `3.11.9` environment runs `torch 2.15.0+cpu` (`torch.cuda.is_available() == False`).
3. **Public VPS, TLS Domain & Production Insurer Validation:**
   - **Status:** `BLOCKED / DEFERRED` (no funded cloud hosting, domain registration, or clinical/actuarial real-claim dataset permitted).

---

### D. Proposed Future Work

1. Provision external `CarDD-4000` raw test images locally (outside Git) to execute live confusion-matrix verification.
2. Add optional CUDA/ONNX Runtime builds for GPU-accelerated YOLOv8s batch inference.
3. Migrate single-process locking & SQLite WAL to PostgreSQL + Redis Streams consumer groups when scaling past `1` Flask/Gunicorn app process.
4. Configure managed cloud VPS, TLS certificates, and encrypted off-host object storage backups once cloud budget is approved.

---

## 2. EXP-04 & Historical Asset Preservation Verification

Recalculated SHA-256 digests on `2026-12-13` match baseline hashes recorded at the start of Phase 5 byte-for-byte:

| Artifact Path | Baseline SHA-256 | Post-Phase 8 SHA-256 | Match |
|---|---|---|---|
| `models/cardd4000/yolov8s_best.pt` | `691BE3124F59F17E621A4F35221C16386BB96D33B4E99A058611A24231DC8003` | `691BE3124F59F17E621A4F35221C16386BB96D33B4E99A058611A24231DC8003` | **EXACT MATCH** |
| `reports/cardd4000/exp04_evaluation_results.json` | `91D96F33DF406CCFB49FD1A6456A06B91E5BBB32490D145FA7BDDF4404DC4451` | `91D96F33DF406CCFB49FD1A6456A06B91E5BBB32490D145FA7BDDF4404DC4451` | **EXACT MATCH** |

`git status -s` shows changes strictly limited to `M README.md`, `?? research/`, and `?? FINAL_PROJECT_REPORT.md` (with zero Git commits, resets, or history changes).

---

## 3. Created and Modified Files Summary

### Modified Existing Files
- `README.md` — Appended Section 16 (Research Evaluation, Reproducibility & Paper links and reproduction steps).

### Newly Created Files
- `FINAL_PROJECT_REPORT.md` — This final validation & reproducibility summary.
- `research/README.md`, `research/configs/experiment_suite.json`
- `research/inventory/research_inventory.json`, `research/inventory/RESEARCH_INVENTORY.md`
- `research/scripts/build_inventory.py`, `research/scripts/exp_model_eval.py`, `research/scripts/exp_api_perf.py`, `research/scripts/exp_worker_recovery.py`, `research/scripts/build_paper_docs.py`
- `research/results/experiment_registry.json`, `exp_05a_model_eval.json`, `exp_05a_model_latency_raw.csv`, `exp_05b_api_perf.json`, `exp_05b_api_perf_raw.csv`, `exp_05c_worker_recovery.json`, `exp_05c_worker_tasks_raw.csv`
- `research/logs/exp_05a_model_eval.log`, `exp_05b_api_perf.log`, `exp_05c_worker_recovery.log`
- `research/analysis/README.md`, `research/analysis/analyze_and_plot.py`
- `research/tables/` & `research/paper/tables/`: `table1_model_historical_accuracy.{csv,md}` through `table6_container_resources.{csv,md}`
- `research/plots/` & `research/paper/figures/`: `fig1_historical_model_comparison.{png,pdf}` through `fig6_container_resource_profile.{png,pdf}`
- `research/paper/abstract.md`, `research/paper/references.md`, `research/paper/ClaimSense_AI_Research_Paper.md`, `ClaimSense_AI_Research_Paper.docx`, `ClaimSense_AI_Research_Paper.pdf`

---

## 4. Exact Reproducibility Commands

```powershell
# All commands executed from ClaimSense-AI/
python -m pytest tests/ --ignore=tests/load -v -rs
docker compose --profile backup config -q
docker compose --profile backup ps
python scripts/monitor_stack.py --json
python research/scripts/build_inventory.py
python research/scripts/exp_model_eval.py
python research/scripts/exp_api_perf.py
python research/scripts/exp_worker_recovery.py
python research/analysis/analyze_and_plot.py
python research/scripts/build_paper_docs.py
```
