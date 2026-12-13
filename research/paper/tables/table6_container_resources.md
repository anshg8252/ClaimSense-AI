### Table 6: Docker Compose Container Resource Footprint (Steady vs Post-Recovery)

*Source: research/results/exp_05c_worker_recovery.json*

| Container | Health | Steady Mem (MiB) | Post-Recovery Mem (MiB) | Steady CPU (%) | Restart Count |
| --- | --- | --- | --- | --- | --- |
| claimsense-app | healthy | 465.2 (11.36%) | 482.3 (11.78%) | 0.04% | 0 |
| claimsense-worker | healthy | 390.8 (9.54%) | 352.2 (8.60%) | 0.34% | 0 |
| claimsense-redis | healthy | 7.6 (1.49%) | 5.5 (1.08%) | 0.72% | 0 |
| claimsense-nginx | healthy | 16.1 (6.28%) | 15.0 (5.84%) | 0.00% | 0 |
| claimsense-backup | healthy | 15.5 (6.05%) | 15.2 (5.92%) | 0.00% | 0 |
