### Table 1: Immutable Historical Model Evaluation Metrics

*Source: reports/cardd4000/exp04_evaluation_results.json & reports/phase5/evaluation_results.json (Live test re-eval BLOCKED locally)*

| Experiment / Model | Dataset Split (Test N) | Precision | Recall | F1-Score | mAP@50 | mAP@50-95 | Reported Batch-1 Latency (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Phase 5 Legacy (YOLOv8n) | CarDD-300 (45) | 0.3142 | 0.3456 | 0.3291 | 0.1932 | 0.1219 | 47.93 (CPU) |
| CarDD-4000 Baseline (YOLOv8n) | CarDD-4000 (374) | 0.7341 | 0.6387 | 0.6831 (derived) | 0.6909 | 0.5364 | Not recorded in JSON |
| EXP-04 Production (YOLOv8s) | CarDD-4000 (374) | 0.8064 | 0.6551 | 0.7229 | 0.7135 | 0.5629 | 41.85 (RTX 3050 FP16) |
