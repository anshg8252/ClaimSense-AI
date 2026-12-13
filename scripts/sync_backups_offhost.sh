#!/usr/bin/env bash
# Encrypted off-host backup replication script for ClaimSense AI.
# Transfers ONLY AES-256 encrypted archives (.db.enc) and their .sha256 manifests;
# refuses to push plaintext SQLite databases off-host.
set -euo pipefail

BACKUP_DIR="${1:-./backups}"
TARGET="${BACKUP_OFFHOST_TARGET:-${2:-}}"
METHOD="${BACKUP_SYNC_METHOD:-auto}" # auto, aws, rclone, rsync

if [[ -z "$TARGET" ]]; then
    echo "[ERROR] Set BACKUP_OFFHOST_TARGET (e.g. s3://bucket/path or user@host:/srv/backups) or pass as arg 2." >&2
    exit 2
fi

if [[ ! -d "$BACKUP_DIR" ]]; then
    echo "[ERROR] Backup directory does not exist: $BACKUP_DIR" >&2
    exit 1
fi

shopt -s nullglob
enc_files=("$BACKUP_DIR"/*.db.enc)
if [[ ${#enc_files[@]} -eq 0 ]]; then
    echo "[ERROR] No encrypted backup archives (*.db.enc) found in $BACKUP_DIR. Run backup_database.py --encrypt first." >&2
    exit 1
fi

# Verify local SHA-256 manifests before syncing
for enc in "${enc_files[@]}"; do
    sha_file="${enc}.sha256"
    if [[ ! -f "$sha_file" ]]; then
        echo "[ERROR] Missing SHA-256 manifest for $enc" >&2
        exit 1
    fi
    (cd "$BACKUP_DIR" && sha256sum -c "$(basename "$sha_file")")
done

if [[ "$METHOD" == "auto" ]]; then
    if [[ "$TARGET" == s3://* ]]; then
        METHOD="aws"
    elif command -v rclone >/dev/null 2>&1 && [[ "$TARGET" == *:* ]] && [[ "$TARGET" != *@*:* ]]; then
        METHOD="rclone"
    else
        METHOD="rsync"
    fi
fi

echo "[INFO] Replicating encrypted backups via $METHOD -> $TARGET"
case "$METHOD" in
    aws)
        aws s3 sync "$BACKUP_DIR" "$TARGET" \
            --exclude "*" --include "*.db.enc" --include "*.db.enc.sha256" \
            --sse AES256
        ;;
    rclone)
        rclone copy "$BACKUP_DIR" "$TARGET" \
            --include "*.db.enc" --include "*.db.enc.sha256"
        ;;
    rsync)
        rsync -avz --include="*.db.enc" --include="*.db.enc.sha256" --exclude="*" \
            "$BACKUP_DIR/" "$TARGET/"
        ;;
    *)
        echo "[ERROR] Unsupported BACKUP_SYNC_METHOD: $METHOD" >&2
        exit 2
        ;;
esac

echo "[SUCCESS] Encrypted off-host backup replication completed."
