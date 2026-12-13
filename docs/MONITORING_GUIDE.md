# ClaimSense AI — Monitoring and Observability Guide

ClaimSense AI implements lightweight, privacy-preserving observability tailored for single-node Docker Compose operation without heavy external monitoring stacks or paid services.

---

## 1. Monitoring Surfaces

1. **In-App Operational Telemetry (`GET /api/health/metrics`)**
   - Restricted to authenticated `assessor` and `admin` users (`401`/`403` otherwise).
   - Never exposes filesystem paths, host OS strings, passwords, tokens, or claimant PII.
2. **Local Monitoring Dashboard (`http://127.0.0.1/monitoring.html`)**
   - Static UI page querying `/api/health/ready` and `/api/health/metrics` with auto-refresh every `15` seconds for signed-in assessors/admins.
3. **Lightweight Health & Readiness Probes**
   - `GET /api/health`: Liveness + environment summary.
   - `GET /api/health/live`: Process uptime in seconds.
   - `GET /api/health/ready`: Verifies SQLite WAL connectivity/schema, writable upload storage, YOLOv8s EXP-04 checkpoint availability, and strict Redis broker health (`200` ready / `503` degraded).
4. **Host Stack Collector (`scripts/monitor_stack.py`)**
   - Runs on the host machine (keeping `/var/run/docker.sock` out of all containers) and collects Docker container states, healthchecks, **container restart counts (`RestartCount`)**, `docker stats` CPU/RAM, loopback HTTP latencies, SQLite DB/WAL sizes, backup age, and Redis memory.

---

## 2. Metrics Collected

| Category | Metrics |
| --- | --- |
| **Services** | Container running state, healthcheck status, `RestartCount` (`app`, `worker`, `redis`, `nginx`, `backup`) |
| **Compute** | Host & process CPU %, process RSS memory (MB), system RAM %, container `docker stats` CPU/RAM |
| **Database** | SQLite `.db` size, `-wal` size, `-shm` size, `journal_mode`, user/claim counts |
| **Backups** | Total archive count, encrypted `.db.enc` count, newest archive age (hours) & size (KB) |
| **Redis & Queue** | Broker health, `used_memory_mb`, `used_memory_peak_mb`, `connected_clients`, `queue_depth`, `task_counts` (`queued`/`processing`/`completed`/`failed`) |
| **API Latency** | Rolling 500-request ring buffer: `total_requests`, `avg_ms`, `p50_ms`, `p95_ms`, `p99_ms`, `max_ms`, `error_4xx`, `error_5xx`, `recent_5xx_5m`, plus `X-Response-Time-Ms` header |

---

## 3. Alert Thresholds

| Code | Severity | Trigger |
| --- | --- | --- |
| `REDIS_UNAVAILABLE` | `CRITICAL` | Strict Redis broker unreachable |
| `CONTAINER_DOWN` / `CONTAINER_UNHEALTHY` | `CRITICAL` | Any Compose service stopped or unhealthy |
| `READINESS_FAILED` | `CRITICAL` | `GET /api/health/ready` != `200` |
| `QUEUE_BACKLOG_HIGH` / `CRITICAL` | `WARNING` / `CRITICAL` | `queue_depth >= 10` / `>= 50` |
| `FAILED_TASKS_PRESENT` | `WARNING` | `task_counts.failed > 0` |
| `DISK_SPACE_HIGH` / `CRITICAL` | `WARNING` / `CRITICAL` | Partition usage `>= 80%` / `>= 90%` |
| `SQLITE_WAL_LARGE` | `WARNING` | `-wal` file size `>= 64 MB` |
| `NO_BACKUPS_FOUND` / `BACKUP_STALE` | `WARNING` | Zero backups or newest archive `> 36h` old |
| `RECENT_API_5XX` | `WARNING` | Any HTTP `5xx` in last 5 minutes |
| `HIGH_API_LATENCY` | `WARNING` | Rolling `p95_ms >= 2000 ms` |
| `CONTAINER_RESTARTS_DETECTED` | `WARNING` | `RestartCount > 0` on any service |

---

## 4. Structured Logging, Redaction & Bounded Log Storage

- **Structured JSON Logs (`JSON_LOGGING=true`):** Outputs UTC timestamp, level, logger name, message, `X-Request-ID`, duration/method/path context.
- **Secret & Token Redaction (`backend/utils/logger.py`):** Automatically masks URL credentials (`redis://:***@...`), `Bearer` tokens, and `secret_key` / `redis_password` / `backup_encryption_key` / `password` / `csrf_token` / `authorization` / `cookie` values in formatted JSON logs.
- **Bounded Log Rotation:**
  - Every service in `docker-compose.yml` configures Docker `json-file` log rotation with `max-size: "10m"` and `max-file: "5"` (hard ceiling of `50 MB` per container / `250 MB` across all 5 services).
  - Optional file logging inside Flask uses `RotatingFileHandler` (`LOG_FILE_PATH`, default `10 MB` x `5` backups).

---

## 5. Host Monitoring Commands

```powershell
# Human-readable health + restart + resource report
python scripts/monitor_stack.py

# Machine-readable JSON snapshot
python scripts/monitor_stack.py --json --snapshot logs/monitoring_snapshot.json

# Strict alert check (exits 1 on any WARNING or CRITICAL alert)
python scripts/monitor_stack.py --strict
```
