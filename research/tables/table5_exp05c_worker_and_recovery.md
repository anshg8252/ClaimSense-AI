### Table 5: EXP-05C Background Worker Queue Execution & Container Restart Recovery

*Source: research/results/exp_05c_worker_recovery.json (EXP-05C-WORKER-RECOVERY)*

| Metric / Operation | Sample Count (n) | Mean ± Std (s) | 95% Student-t CI (s) | Min / Max (s) |
| --- | --- | --- | --- | --- |
| Async Queue Wait (Submit -> Start) | 9 tasks (3 runs) | 0.024 ± 0.008 | [0.004, 0.044] | 0.008 / 0.036 |
| Worker Execution Time (OCR + YOLO + Verify) | 9 tasks (3 runs) | 0.519 ± 0.005 | [0.506, 0.533] | 0.509 / 0.535 |
| End-to-End Claim Pipeline Time | 9 tasks (3 runs) | 0.568 ± 0.015 | [0.531, 0.605] | 0.536 / 0.594 |
| Worker Restart -> Healthy Recovery | 3 trials | 8.243 ± 1.337 | [4.921, 11.565] | 7.421 / 9.786 |
| Redis Restart -> Healthy + API Ready | 3 trials | 11.261 ± 0.083 | [11.056, 11.466] | 11.212 / 11.356 |
