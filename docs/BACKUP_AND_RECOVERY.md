# ClaimSense AI — Database Backup, Encryption, Off-Host Replication & Recovery Guide

This document defines the production SQLite WAL backup, encryption, retention, off-host transfer, and verified restore procedures for ClaimSense AI.

---

## 1. SQLite Durability Configuration

- **Journal Mode:** `WAL` (`PRAGMA journal_mode=WAL`) when `SQLITE_WAL_MODE=true`.
- **Synchronization:** `PRAGMA synchronous=NORMAL` (crash-safe with WAL, avoids full fsync stalls per commit).
- **Concurrency & Timeouts:** `PRAGMA busy_timeout=15000` (15 s) and `PRAGMA wal_autocheckpoint=1000`.
- **Integrity:** Atomic schema creation and compatibility migrations use `BEGIN IMMEDIATE` inside `backend/database/db.py`.

---

## 2. Backup Procedures

ClaimSense AI uses Python's `sqlite3.Connection.backup()` online snapshot API (`scripts/backup_database.py`), which reads committed SQLite and WAL pages atomically without blocking active application readers or writers.

### A. One-Shot Encrypted Backup

```bash
export BACKUP_ENCRYPTION_KEY="your-strong-passphrase-at-least-12-chars"
python scripts/backup_database.py \
  --db data/claimsense.db \
  --dest backups \
  --retention-days 30 \
  --encrypt
```

Outputs:
- `backups/claimsense_YYYYMMDD_HHMMSS.db.enc` (AES-256 encrypted SQLite snapshot)
- `backups/claimsense_YYYYMMDD_HHMMSS.db.enc.sha256` (cryptographic digest manifest)

Plaintext staging files are deleted immediately after encryption and SHA-256 generation.

### B. Automated Scheduling

#### Option 1 — Docker Compose `backup` profile container
Start the optional `backup` service alongside core services:

```bash
docker compose --profile backup up -d
```

This runs `scripts/backup_database.py --loop --interval-hours 24` against the shared `claimsense_data` volume (mounted `:ro`) and writes snapshots to `claimsense_backups`. When `BACKUP_ENCRYPTION_KEY` is configured in `.env`, all scheduled snapshots are encrypted automatically.

#### Option 2 — Linux Host Cron (02:00 UTC daily)
```cron
0 2 * * * cd /opt/claimsense && docker compose exec -T app python scripts/backup_database.py --db /app/data/claimsense.db --dest /app/backups --retention-days 30 --encrypt && ./scripts/sync_backups_offhost.sh /var/lib/docker/volumes/claimsense-ai_claimsense_backups/_data
```

---

## 3. Off-Host Backup Strategy & Privacy Rules

1. **Encryption before transit:** Only `.db.enc` archives and `.db.enc.sha256` manifests may leave the host. `scripts/sync_backups_offhost.sh` enforces checksum verification and excludes unencrypted `.db` files.
2. **Supported off-host targets (`BACKUP_OFFHOST_TARGET`):**
   - Private S3-compatible bucket (`s3://my-private-bucket/claimsense-backups/` with `--sse AES256`)
   - Remote SSH/rsync backup server (`backup@offhost.example:/srv/claimsense-backups/`)
   - Private cloud storage via `rclone`
3. **Retention Policy:**
   - **Local backups:** `30` days (`BACKUP_RETENTION_DAYS=30`), pruned automatically by `prune_old_backups()`.
   - **Off-host immutable/versioned backups:** Recommended `90` days for audit compliance.
4. **Customer Data & Research Separation:**
   - Production database backups, uploaded claim documents (`uploads/`), and claim evidence PDFs contain sensitive claimant data and MUST NEVER be committed to Git, stored in `reports/cardd4000`, `reports/phase5`, or `research/`, or shared publicly.

---

## 4. Verification & Restore Runbook

### Verify Archive Integrity Before Restore

```bash
export BACKUP_ENCRYPTION_KEY="your-strong-passphrase"
python scripts/backup_database.py --verify backups/claimsense_20261213_020000.db.enc
```

Verification checks:
1. `.sha256` manifest matches the archive bytes.
2. AES-256 decryption succeeds cleanly into an isolated temporary directory.
3. SQLite `PRAGMA integrity_check` returns `ok`.

### Full Database Restore (Single-Process Safe Procedure)

1. **Stop writers (`app` and `worker`) so no live SQLite WAL connections remain open:**
   ```bash
   docker compose stop app worker
   ```
2. **Run verified restore (`--force` creates a timestamped `.pre_restore_*.db` safety snapshot before replacing):**
   ```bash
   docker compose run --rm -T app python scripts/backup_database.py \
     --restore /app/backups/claimsense_20261213_020000.db.enc \
     --target /app/data/claimsense.db \
     --force
   ```
   `restore_sqlite_database()` verifies checksums, decrypts into a temporary directory, checks `PRAGMA integrity_check` and required ClaimSense tables (`users`, `claims`, `processing_tasks`), saves a `.pre_restore_*.db` snapshot, removes stale `-wal`/`-shm` sidecars, writes atomically into the target path, and re-runs `PRAGMA integrity_check`.
3. **Start services and verify readiness:**
   ```bash
   docker compose up -d app worker
   curl -fsS http://127.0.0.1/api/health/ready
   ```
