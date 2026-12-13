# ClaimSense AI — Local Production Readiness & Operations Guide

This guide documents local Docker Compose production operation on Windows/WSL2 (no cloud hosting required) along with deferred future HTTPS/VPS requirements.

---

## 1. Architecture & Local Binding

Services managed in `docker-compose.yml`:
- **`nginx` (`nginx:1.25-alpine`):** Edge reverse proxy bound **strictly to loopback** (`127.0.0.1:80:80`). Never exposed on `0.0.0.0`.
- **`app` (`claimsense-ai-app`):** Single-process Gunicorn (`--workers 1 --threads 8 --worker-class gthread`) behind Nginx (`ProxyFix`), enforcing CSRF, session expiry, active-user authorization, upload pre-validation, and YOLOv8s CarDD-4000 (`models/cardd4000/yolov8s_best.pt`).
- **`worker` (`claimsense-ai-worker`):** Strict Redis task worker (`--broker redis --skip-schema-init`) using atomic `BLMOVE` and processing-list recovery.
- **`redis` (`redis:7-alpine`):** Internal-only (`expose: 6379`) password-authenticated (`--requirepass`) message broker with AOF persistence (`--appendonly yes --appendfsync everysec`).
- **`backup` (`claimsense-ai-backup`, optional `--profile backup`):** Scheduled daily AES-256 encrypted SQLite WAL snapshots and 30-day retention pruning.

All runtime containers enforce `no-new-privileges:true`, `cap_drop: ALL`, `read_only: true` root filesystems with size-capped `tmpfs`, and CPU/memory/PID resource limits.

---

## 2. Local Environment Configuration (`.env`)

Required keys in untracked `.env` (see `.env.example`):

| Variable | Local Docker Value | Notes |
| --- | --- | --- |
| `SECRET_KEY` | >= 32-char random secret | Refuses production boot if weak/missing |
| `REDIS_PASSWORD` | >= 12-char random secret | Shared by `redis`, `app`, `worker` |
| `SESSION_COOKIE_SECURE` | `false` | Required for local HTTP-only `127.0.0.1:80` |
| `BACKUP_ENCRYPTION_KEY` | >= 12-char random passphrase | Enables AES-256 `.db.enc` snapshots |
| `CORS_ALLOWED_ORIGINS` | `http://localhost,http://127.0.0.1,http://localhost:5001` | Explicit origin whitelist |
| `PERMANENT_SESSION_LIFETIME_MINUTES` | `480` | Sliding session lifetime |
| `MAX_IMAGE_PIXELS` | `25000000` | Pillow decompression-bomb guard |

---

## 3. Startup, Shutdown & Restart Commands

### Validate Configuration
```powershell
docker compose --profile backup config -q
```

### Build Without External BuildKit TLS Lookup
If your local proxy intercepts Docker Hub TLS during `# syntax=docker/dockerfile:1` frontend resolution, use classic builder:
```powershell
$env:DOCKER_BUILDKIT = "0"
$env:COMPOSE_DOCKER_CLI_BUILD = "0"
docker compose build app worker backup
```

### Start Local Production Stack (With Automated Encrypted Backup Service)
```powershell
docker compose --profile backup up -d
```

### Inspect Status & Logs
```powershell
docker compose --profile backup ps
docker compose logs -f app worker redis nginx backup
```

### Graceful Stop (Preserves All Named Volumes & Database)
```powershell
docker compose --profile backup stop
```
> **WARNING:** Never run `docker compose down -v` or `docker volume prune` unless you intend to permanently erase database records, uploaded claim evidence, reports, and backups.

---

## 4. Backup, Verification & Restore

See [docs/BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) for the complete runbook. Quick commands:

```powershell
# Trigger an on-demand encrypted backup
docker compose --profile backup exec -T backup python scripts/backup_database.py --db /app/data/claimsense.db --dest /app/backups --retention-days 30 --encrypt

# Verify integrity of a backup archive
docker compose --profile backup exec -T backup python scripts/backup_database.py --verify /app/backups/<archive>.db.enc

# Test restore into an isolated test file (never overwrites live DB)
docker compose --profile backup exec -T backup python scripts/backup_database.py --restore /app/backups/<archive>.db.enc --target /tmp/restore_verify.db
```

---

## 5. Local Troubleshooting

1. **Docker build fails with `x509: certificate signed by unknown authority` on `docker/dockerfile:1`:**
   - Ensure `Dockerfile` omits external `# syntax=` frontends or build with `$env:DOCKER_BUILDKIT="0"; $env:COMPOSE_DOCKER_CLI_BUILD="0"`.
2. **Corporate HTTP proxy blocks `http://127.0.0.1` from Python/CLI scripts:**
   - Bypass the system proxy when testing loopback (`curl.exe --noproxy "*" http://127.0.0.1/api/health` or `ProxyHandler({})` in Python).
3. **Browser drops login session on `http://127.0.0.1`:**
   - Verify `SESSION_COOKIE_SECURE=false` is set in `.env` for local HTTP-only testing, then restart `app`.
4. **`/api/health/ready` returns `503`:**
   - Check `docker compose ps` and `docker logs claimsense-redis` / `claimsense-app`; verify `REDIS_PASSWORD` matches across `.env` and running containers (use `docker compose up -d --force-recreate` after `.env` edits).

---

## 6. Deferred Future Cloud / HTTPS Requirements (Not Provisioned)

When cloud hosting and a domain become available later, apply these additional steps before exposing the application publicly:

1. **VPS Sizing:** Ubuntu LTS (22.04/24.04), >= 4 vCPU, >= 8 GiB RAM, >= 40 GiB SSD (optional NVIDIA GPU for faster YOLO inference), Docker Engine + Docker Compose v2.
2. **Firewall & Ports:** Restrict inbound host firewall (`UFW`) to `22/tcp` (SSH key-only), `80/tcp` (ACME challenge + redirect), and `443/tcp` (HTTPS). Keep `5001` and `6379` internal-only on Docker bridge network.
3. **DNS & TLS Certificates:** Point domain `A`/`AAAA` record to the VPS IP, terminate HTTPS in Nginx using Let's Encrypt (`certbot`) certificates, redirect all HTTP port `80` traffic (`301`) to HTTPS `443`, and enable `Strict-Transport-Security` (`HSTS`) after TLS validation.
4. **Production Cookie & Origin Updates in `.env`:**
   - Set `SESSION_COOKIE_SECURE=true` (or omit to default to `True` in production).
   - Update `CORS_ALLOWED_ORIGINS=https://your-domain.example`.
   - Bind Nginx public listener to `80:80` and `443:443`.
5. **Off-Host Encrypted Backup Replication:** Schedule [scripts/sync_backups_offhost.sh](../scripts/sync_backups_offhost.sh) to copy `.db.enc` and `.db.enc.sha256` files off the VPS with `90`-day off-host retention.
