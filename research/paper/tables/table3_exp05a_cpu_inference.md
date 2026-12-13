### Table 3: EXP-05A Batch-1 CPU Inference Latency & Memory Footprint (n=3 runs x 10 iters, 640x640)

*Source: research/results/exp_05a_model_eval.json (EXP-05A-MODEL-LATENCY-CPU, torch CPU-only 2.15.0+cpu)*

| Checkpoint | Params | Size (MB) | Run Mean ± Std (ms) | 95% Student-t CI (ms) | Pooled p50 / p95 / p99 (ms) | Throughput (FPS) | RSS Delta (MB) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| EXP-04 YOLOv8s | 11,137,922 | 21.46 | 103.72 ± 0.33 | [102.88, 104.55] | 103.91 / 107.71 / 108.19 | 9.64 | 53.52 |
| CarDD-4000 YOLOv8n | 3,139,218 | 6.19 | 46.42 ± 3.30 | [38.22, 54.62] | 44.81 / 58.89 / 73.60 | 21.54 | 6.58 |
| Phase 5 YOLOv8n | 3,139,218 | 6.17 | 43.90 ± 2.17 | [38.50, 49.30] | 42.82 / 48.96 / 64.30 | 22.78 | 0.50 |
