# ClaimSense AI — Research & Reproducibility Workspace

This directory isolates all **Phase 5 (Scientific Research Experiments)**, **Phase 6 (Result Analysis & Visualization)**, and **Phase 7 (Academic Research Paper)** artifacts from the immutable historical `YOLOv8s CarDD-4000 EXP-04` research assets.

## Preservation Guarantee

Historical assets remain unmodified and read-only during all research experiments:
- Production model checkpoint: `models/cardd4000/yolov8s_best.pt`
- Immutable EXP-04 evaluation report: `reports/cardd4000/exp04_evaluation_results.json`
- Phase 5 baseline metrics: `reports/phase5/evaluation_results.json`, `reports/phase5/evaluation_metrics.csv`
- Historical manifests and dataset definitions under `datasets/`

## Directory Structure

```text
research/
├── README.md                     # This guide
├── inventory/                    # Phase 5 Step 1 environment, checkpoint & dataset audit
│   ├── RESEARCH_INVENTORY.md
│   └── research_inventory.json
├── configs/                      # Experiment suite parameters & seeds
│   └── experiment_suite.json
├── scripts/                      # Reproducible Phase 5 experiment runners
│   ├── build_inventory.py
│   ├── exp_model_eval.py
│   ├── exp_api_perf.py
│   └── exp_worker_recovery.py
├── results/                      # Immutable raw JSON/CSV experiment outputs & registry
│   └── experiment_registry.json
├── logs/                         # Timestamped execution logs (no PII/secrets)
├── analysis/                     # Phase 6 reproducible statistical analysis & plotting scripts
│   ├── README.md
│   └── analyze_and_plot.py
├── plots/                        # Publication-quality PNG (300 DPI) and PDF figures
├── tables/                       # Summary CSV and Markdown tables with 95% CIs
└── paper/                        # Phase 7 academic manuscript, abstract, references, DOCX/PDF
    ├── ClaimSense_AI_Research_Paper.md
    ├── ClaimSense_AI_Research_Paper.docx
    ├── ClaimSense_AI_Research_Paper.pdf
    ├── abstract.md
    ├── references.md
    ├── figures/
    └── tables/
```

## Quick Reproduction Commands

```powershell
# Run from repository root: ClaimSense-AI/
python research/scripts/build_inventory.py
python research/scripts/exp_model_eval.py
python research/scripts/exp_api_perf.py
python research/scripts/exp_worker_recovery.py
python research/analysis/analyze_and_plot.py
```

> **Note on Dataset Availability:** Raw CarDD-4000 and CarDD-300 JPEG images are excluded from this repository (only label manifests and precomputed EXP-04/Phase-5 evaluation JSON reports are committed). Therefore, live mAP/confusion-matrix re-evaluation on raw test images is explicitly recorded as `BLOCKED / NOT AVAILABLE`, while checkpoint latency/footprint benchmarks (`EXP-05A`), live Docker HTTP latency/throughput (`EXP-05B`), and Redis worker execution/restart recovery (`EXP-05C`) are executed and measured directly.
