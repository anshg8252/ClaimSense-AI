# ClaimSense AI — Phase 5 Research Inventory

- **Generated (UTC):** `2026-12-13T00:22:36.325098+00:00`
- **Python / Platform:** `3.11.9` on `Windows-10-10.0.26300-SP0`
- **CPU / RAM / Disk Free:** `12 logical cores` / `15.23 GB RAM` / `12.57 GB free`
- **Host GPU (`nvidia-smi`):** `NVIDIA GeForce RTX 2050, 4096 MiB, 610.91` (PyTorch CUDA active: `False`, torch `2.15.0+cpu`)

## Model Checkpoints

| Checkpoint Path | Size (MB) | SHA-256 | Immutable |
|---|---:|---|---|
| `models/cardd4000/yolov8n_best.pt` | 6.19 | `B70D917C3FB00FDE5BE53516F5ADEF1CC13D77EDBFA3382FE15C26B5C679BD9E` | No |
| `models/cardd4000/yolov8s_best.pt` | 21.46 | `691BE3124F59F17E621A4F35221C16386BB96D33B4E99A058611A24231DC8003` | YES |
| `models/phase5/best.pt` | 6.17 | `90D489E46FF8521EDFF88D522F0FEFFA164AC38A53B84700594C02A69E515565` | No |

## Local Dataset Directories

| Dataset Directory | Total Files | Image Files | YOLO Labels | Status |
|---|---:|---:|---:|---|
| `CarDD_300` | 305 | 0 | 300 | `BLOCKED_IMAGES_NOT_AVAILABLE_LOCALLY` |
| `CarDD_DomainAdaptation_v1` | 14 | 0 | 0 | `BLOCKED_IMAGES_NOT_AVAILABLE_LOCALLY` |
| `CarDD_Independent_Val_v1` | 113 | 0 | 0 | `BLOCKED_IMAGES_NOT_AVAILABLE_LOCALLY` |
| `phase9_20_benchmark` | 1 | 0 | 0 | `BLOCKED_IMAGES_NOT_AVAILABLE_LOCALLY` |

## Immutable Historical Reports

| Report Path | Bytes | SHA-256 |
|---|---:|---|
| `reports/cardd4000/exp04_evaluation_results.json` | 3476 | `91D96F33DF406CCFB49FD1A6456A06B91E5BBB32490D145FA7BDDF4404DC4451` |
| `reports/phase5/evaluation_results.json` | 1527 | `A5A4515BF334DD70EBF211979DA6BDC17A392EAB58F4BC77F0E01319AE0C5CC5` |
| `reports/phase5/evaluation_metrics.csv` | 356 | `880ACD70F6B3E5DF8D1D816BFC6E91E8D8364E7558F62B13CE5F92E76FF5948F` |

## Recorded Methodological Limitations

- Raw CarDD-4000 and CarDD-300 image files are excluded from Git (.gitignore); only label files and manifests exist locally, so fresh ground-truth mAP/confusion-matrix runs are BLOCKED.
- Host has NVIDIA GeForce RTX 2050 (nvidia-smi), but active Python 3.11 environment has CPU-only PyTorch (+cpu), so live local inference runs execute on CPU.
- Statistical packages scipy and pandas are not installed; analysis uses Python stdlib statistics/math Student-t confidence intervals.
