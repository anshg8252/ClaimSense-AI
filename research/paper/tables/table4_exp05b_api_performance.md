### Table 4: EXP-05B Live Docker HTTP API Latency & Throughput (Nginx -> Gunicorn gthread -> SQLite WAL)

*Source: research/results/exp_05b_api_perf.json (EXP-05B-API-PERF, n=3 runs per concurrency level)*

| Endpoint | Concurrency (c) | Success / Total | Mean ± Std (ms) | 95% t-CI Mean (ms) | p50 / p95 / p99 (ms) | Throughput Mean ± Std (req/s) |
| --- | --- | --- | --- | --- | --- | --- |
| GET /api/health/ready | 1 | 90 / 90 (0.0% err) | 8.68 ± 0.36 | [7.79, 9.57] | 5.74 / 24.08 / 27.21 | 109.44 ± 4.23 |
| GET /api/health/ready | 2 | 90 / 90 (0.0% err) | 11.79 ± 1.79 | [7.33, 16.24] | 8.39 / 30.18 / 33.23 | 163.81 ± 27.83 |
| GET /api/health/ready | 4 | 90 / 90 (0.0% err) | 20.76 ± 1.32 | [17.48, 24.05] | 21.12 / 37.62 / 45.02 | 172.39 ± 8.85 |
| GET /api/claims/<id> | 1 | 90 / 90 (0.0% err) | 15.58 ± 3.55 | [6.77, 24.39] | 10.43 / 34.31 / 34.92 | 64.26 ± 15.22 |
| GET /api/claims/<id> | 2 | 90 / 90 (0.0% err) | 18.30 ± 1.12 | [15.52, 21.07] | 16.67 / 33.77 / 39.60 | 104.70 ± 8.86 |
| GET /api/claims/<id> | 4 | 90 / 90 (0.0% err) | 43.53 ± 1.20 | [40.55, 46.50] | 43.75 / 63.59 / 71.95 | 88.50 ± 1.59 |
| POST /api/claims/<id>/verdict | 1 | 18 / 18 (0.0% err) | 26.72 ± 2.60 | [20.26, 33.18] | 22.29 / 43.66 / 44.22 | 36.64 ± 3.61 |
| POST /api/claims/<id>/verdict | 2 | 18 / 18 (0.0% err) | 44.00 ± 3.68 | [34.86, 53.15] | 45.48 / 59.06 / 70.27 | 42.99 ± 2.28 |
