# ClaimSense AI — Phase 6 Statistical Analysis & Visualization

This directory contains the reproducible analysis and plotting pipeline (`analyze_and_plot.py`) for **ClaimSense AI Phase 5 Experiments** and immutable historical benchmarks.

## Provenance & Separation of Results

- **Historical Immutable Baseline (`reports/cardd4000/exp04_evaluation_results.json`, `reports/phase5/evaluation_results.json`):** Accuracy metrics (`Precision`, `Recall`, `F1-Score`, `mAP@50`, `mAP@50-95`, per-class AP, RTX 3050 GPU latencies) generated on external CarDD-4000 (`374` test images) and CarDD-300 (`45` test images) splits prior to local containerization.
- **New Phase 5 Experiments (`research/results/`):**
  - `EXP-05A-MODEL-LATENCY-CPU`: Fresh CPU batch=1 latency and memory footprint measurements across `yolov8s_best.pt`, `yolov8n_best.pt`, and `phase5/best.pt` (`3` runs × `10` iterations after `2` warm-up calls). Raw CarDD ground-truth accuracy re-evaluation is explicitly marked `BLOCKED_IMAGES_NOT_AVAILABLE_LOCALLY`.
  - `EXP-05B-API-PERF`: Controlled HTTP API latency percentiles (`p50`, `p95`, `p99`, mean ± std, 95% Student's t-CI) and throughput (`req/s`) across concurrency levels `c ∈ {1, 2, 4}` against the live Docker Compose stack.
  - `EXP-05C-WORKER-RECOVERY`: Asynchronous claim pipeline queue wait vs execution time (`3` batches × `3` tasks), E2E verdict + PDF report verification, Docker container resource utilization, and live worker/Redis restart recovery timings (`3` trials each).

## Statistical Methodology

- **Repeated Run Aggregation:** Each quantitative benchmark reports `n = 3` repeated runs (means per run) summarized as **mean ± sample standard deviation** (`ddof=1`) with **two-tailed 95% Student's t confidence intervals** (`t_{0.975, df=n-1}`).
- **Latency Percentiles:** Pooled request/inference latency distributions (`n = 30` to `90` observations per configuration) report `p50` (median), `p95`, `p99`, `min`, and `max` via linear interpolation.
- **Honesty Guardrail:** No fabricated confusion-matrix cells or unavailable image-split metrics are generated. Where raw TP/FP/FN matrices or CarDD test images are unavailable locally, tables and plots note that boundary explicitly.

## Regenerating All Tables and Figures

```powershell
# From ClaimSense-AI repository root:
python research/analysis/analyze_and_plot.py
```

Outputs are written identically to:
- `research/tables/` and `research/paper/tables/` (`.csv` and `.md`)
- `research/plots/` and `research/paper/figures/` (`.png` at 300 DPI and vector `.pdf`)
