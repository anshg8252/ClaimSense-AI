"""Zero-downtime online SQLite database backup and restore utility for ClaimSense AI.

Supports:
- Online atomic backups via Python's sqlite3 backup API (WAL-safe).
- Optional AES-256 encryption using `cryptography` (AES-256-GCM) or system `openssl`
  (`aes-256-cbc -pbkdf2 -iter 600000`) with passphrase passed via environment variable.
- SHA-256 checksum manifests, PRAGMA integrity_check verification, and schema validation.
- Safe verified restore with pre-restore safety snapshots and stale WAL/SHM cleanup.
- Configurable retention pruning and optional scheduled loop execution.
"""
import argparse
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, Tuple

DEFAULT_REQUIRED_TABLES: Tuple[str, ...] = ("users", "claims", "processing_tasks")
_ENC_HEADER = b"CSENCv1:"


def _find_openssl_binary() -> Optional[str]:
    """Locate an OpenSSL CLI executable across PATH and common Windows Git paths."""
    found = shutil.which("openssl")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\Git\usr\bin\openssl.exe",
        r"C:\Program Files (x86)\Git\usr\bin\openssl.exe",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def calculate_sha256(file_path: Path) -> str:
    """Computes the SHA-256 digest of a file in 64 KB chunks."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_backup_checksum(backup_path: Path) -> bool:
    """Verify `.sha256` sidecar file matches `backup_path` when present."""
    backup_path = Path(backup_path).resolve()
    checksum_path = backup_path.with_name(f"{backup_path.name}.sha256")
    if not checksum_path.exists():
        return True
    try:
        expected = checksum_path.read_text(encoding="utf-8").strip().split()[0].lower()
        actual = calculate_sha256(backup_path).lower()
        ok = bool(expected) and expected == actual
        if not ok:
            print(f"[ERROR] Checksum mismatch for '{backup_path.name}'", file=sys.stderr)
        return ok
    except Exception as exc:
        print(f"[ERROR] Could not verify checksum for '{backup_path.name}': {exc}", file=sys.stderr)
        return False


def encrypt_backup_file(source_path: Path, dest_enc_path: Path, passphrase: str) -> Path:
    """Encrypt a SQLite backup file using AES-256 without exposing passphrase on argv."""
    if not passphrase or len(passphrase) < 12:
        raise ValueError("Backup encryption passphrase must be at least 12 characters.")

    source_path = Path(source_path).resolve()
    dest_enc_path = Path(dest_enc_path).resolve()
    dest_enc_path.parent.mkdir(parents=True, exist_ok=True)

    # Prefer PyCA cryptography AES-256-GCM if installed
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
        import base64

        salt = os.urandom(16)
        nonce = os.urandom(12)
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=600_000,
        )
        key = kdf.derive(passphrase.encode("utf-8"))
        ciphertext = AESGCM(key).encrypt(nonce, source_path.read_bytes(), _ENC_HEADER)
        dest_enc_path.write_bytes(_ENC_HEADER + b"GCM:" + salt + nonce + ciphertext)
        return dest_enc_path
    except ImportError:
        pass

    openssl_bin = _find_openssl_binary()
    if not openssl_bin:
        raise RuntimeError(
            "No encryption backend available: install `cryptography` or ensure `openssl` is installed."
        )

    tmp_out = dest_enc_path.with_suffix(dest_enc_path.suffix + ".tmp")
    env = os.environ.copy()
    env["_CLAIMSENSE_ENC_PASS"] = passphrase
    try:
        proc = subprocess.run(
            [
                openssl_bin,
                "enc",
                "-aes-256-cbc",
                "-pbkdf2",
                "-iter",
                "600000",
                "-md",
                "sha256",
                "-salt",
                "-in",
                str(source_path),
                "-out",
                str(tmp_out),
                "-pass",
                "env:_CLAIMSENSE_ENC_PASS",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"OpenSSL encryption failed: {proc.stderr.strip()}")
        tmp_out.replace(dest_enc_path)
        return dest_enc_path
    except Exception:
        tmp_out.unlink(missing_ok=True)
        raise


def decrypt_backup_file(enc_path: Path, dest_plain_path: Path, passphrase: str) -> Path:
    """Decrypt a `.db.enc` archive using matching AES-256 backend without exposing passphrase on argv."""
    if not passphrase:
        raise ValueError("Passphrase is required to decrypt backup archive.")

    enc_path = Path(enc_path).resolve()
    dest_plain_path = Path(dest_plain_path).resolve()
    raw = enc_path.read_bytes()

    if raw.startswith(_ENC_HEADER + b"GCM:"):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

        payload = raw[len(_ENC_HEADER + b"GCM:") :]
        salt, nonce, ciphertext = payload[:16], payload[16:28], payload[28:]
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=600_000,
        )
        key = kdf.derive(passphrase.encode("utf-8"))
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, _ENC_HEADER)
        dest_plain_path.write_bytes(plaintext)
        return dest_plain_path

    openssl_bin = _find_openssl_binary()
    if not openssl_bin:
        raise RuntimeError(
            "OpenSSL binary not found to decrypt backup archive."
        )

    env = os.environ.copy()
    env["_CLAIMSENSE_DEC_PASS"] = passphrase
    proc = subprocess.run(
        [
            openssl_bin,
            "enc",
            "-d",
            "-aes-256-cbc",
            "-pbkdf2",
            "-iter",
            "600000",
            "-md",
            "sha256",
            "-in",
            str(enc_path),
            "-out",
            str(dest_plain_path),
            "-pass",
            "env:_CLAIMSENSE_DEC_PASS",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        dest_plain_path.unlink(missing_ok=True)
        raise RuntimeError("Backup decryption failed (wrong passphrase or corrupted archive).")
    return dest_plain_path


def backup_sqlite_database(
    source_db_path: Path,
    backup_dir: Path,
    retention_days: int = 30,
    dry_run: bool = False,
    encrypt: bool = False,
    passphrase: Optional[str] = None,
) -> Tuple[bool, Optional[Path], Optional[str]]:
    """Performs an online backup of an SQLite database with optional AES-256 encryption and SHA-256 manifest.

    Returns:
        (success, backup_path, sha256_hash)
    """
    source_db_path = Path(source_db_path).resolve()
    backup_dir = Path(backup_dir).resolve()

    if not source_db_path.exists():
        print(f"[ERROR] Source database does not exist: {source_db_path}", file=sys.stderr)
        return False, None, None

    if source_db_path.stat().st_size == 0:
        print(
            f"[ERROR] Source database is empty (0 bytes): {source_db_path}. "
            f"Refusing to create a silent empty backup. Configure DATABASE_PATH or pass --db.",
            file=sys.stderr,
        )
        return False, None, None

    if encrypt:
        passphrase = (passphrase or os.getenv("BACKUP_ENCRYPTION_KEY", "")).strip()
        if len(passphrase) < 12:
            print(
                "[ERROR] --encrypt requested without valid passphrase (>=12 chars via BACKUP_ENCRYPTION_KEY).",
                file=sys.stderr,
            )
            return False, None, None

    if not dry_run:
        backup_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    plain_filename = f"claimsense_{timestamp}.db"
    plain_path = backup_dir / plain_filename
    final_path = (backup_dir / f"{plain_filename}.enc") if encrypt else plain_path
    checksum_path = backup_dir / f"{final_path.name}.sha256"

    if dry_run:
        print(f"[DRY-RUN] Would backup '{source_db_path}' -> '{final_path}'")
        return True, final_path, "dry-run-hash"

    start_time = time.time()
    try:
        source_conn = sqlite3.connect(f"file:{source_db_path}?mode=ro", uri=True, timeout=15.0)
        dest_conn = sqlite3.connect(str(plain_path))
        try:
            with dest_conn:
                source_conn.backup(dest_conn, pages=100, sleep=0.01)
        finally:
            dest_conn.close()
            source_conn.close()
    except Exception as exc:
        print(f"[ERROR] Backup execution failed: {exc}", file=sys.stderr)
        plain_path.unlink(missing_ok=True)
        return False, None, None

    # Verify plain SQLite integrity immediately after snapshot
    if not verify_backup(plain_path):
        plain_path.unlink(missing_ok=True)
        return False, None, None

    if encrypt:
        try:
            encrypt_backup_file(plain_path, final_path, passphrase)
        except Exception as exc:
            print(f"[ERROR] Backup encryption failed: {exc}", file=sys.stderr)
            final_path.unlink(missing_ok=True)
            return False, None, None
        finally:
            plain_path.unlink(missing_ok=True)

    elapsed = round(time.time() - start_time, 2)
    file_size_bytes = final_path.stat().st_size
    file_size_kb = round(file_size_bytes / 1024, 2)
    sha256_hash = calculate_sha256(final_path)

    # Save cryptographic checksum file
    checksum_path.write_text(f"{sha256_hash}  {final_path.name}\n", encoding="utf-8")

    print(f"[SUCCESS] Database backed up successfully in {elapsed}s:")
    print(f"  Archive:  {final_path} ({file_size_kb} KB)")
    print(f"  Checksum: {sha256_hash}")

    # Retention policy: Prune archives older than retention_days
    if retention_days > 0:
        pruned_count = prune_old_backups(backup_dir, retention_days)
        if pruned_count > 0:
            print(f"[CLEANUP] Pruned {pruned_count} historical backup(s) older than {retention_days} days.")

    return True, final_path, sha256_hash


def prune_old_backups(backup_dir: Path, retention_days: int) -> int:
    """Removes backup archives older than the specified retention window."""
    now = time.time()
    cutoff_time = now - (retention_days * 86400)
    pruned = 0

    for file in backup_dir.glob("claimsense_*.db*"):
        if file.is_file() and file.stat().st_mtime < cutoff_time:
            try:
                file.unlink()
                pruned += 1
            except Exception as e:
                print(f"[WARNING] Could not delete old backup '{file}': {e}", file=sys.stderr)

    return pruned


def verify_backup(
    backup_path: Path,
    *,
    required_tables: Optional[Iterable[str]] = None,
    passphrase: Optional[str] = None,
) -> bool:
    """Verifies SHA-256 sidecar (if present), SQLite PRAGMA integrity_check, and optional schema tables."""
    backup_path = Path(backup_path).resolve()
    if not backup_path.exists():
        print(f"[ERROR] Target file does not exist: {backup_path}", file=sys.stderr)
        return False

    if not verify_backup_checksum(backup_path):
        return False

    if backup_path.name.endswith(".enc"):
        pw = (passphrase or os.getenv("BACKUP_ENCRYPTION_KEY", "")).strip()
        if not pw:
            print("[ERROR] Encrypted archive requires passphrase for integrity verification.", file=sys.stderr)
            return False
        with tempfile.TemporaryDirectory(prefix="cs_verify_") as tmp_dir:
            plain_tmp = Path(tmp_dir) / "decrypted.db"
            try:
                decrypt_backup_file(backup_path, plain_tmp, pw)
            except Exception as exc:
                print(f"[ERROR] {exc}", file=sys.stderr)
                return False
            return verify_backup(plain_tmp, required_tables=required_tables)

    try:
        conn = sqlite3.connect(str(backup_path))
        try:
            cursor = conn.cursor()
            cursor.execute("PRAGMA integrity_check")
            result = cursor.fetchone()
            is_ok = bool(result and str(result[0]).lower() == "ok")
            if is_ok and required_tables:
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
                present = {row[0] for row in cursor.fetchall()}
                missing = [tbl for tbl in required_tables if tbl not in present]
                if missing:
                    print(
                        f"[ERROR] Schema verification failed; missing tables: {', '.join(missing)}",
                        file=sys.stderr,
                    )
                    return False
        finally:
            conn.close()
        print(f"[INTEGRITY] Integrity check for '{backup_path.name}': {'PASS (ok)' if is_ok else 'FAIL'}")
        return is_ok
    except Exception as exc:
        print(f"[ERROR] Integrity verification failed: {exc}", file=sys.stderr)
        return False


def restore_sqlite_database(
    backup_path: Path,
    target_db_path: Path,
    *,
    passphrase: Optional[str] = None,
    create_safety_backup: bool = True,
    required_tables: Optional[Iterable[str]] = DEFAULT_REQUIRED_TABLES,
) -> bool:
    """Restores a verified (plain or encrypted) SQLite backup safely into `target_db_path`.

    Creates a pre-restore safety snapshot when overwriting an existing non-empty database,
    stages restoration into a sibling temp file via `sqlite3.backup()`, verifies integrity and
    required ClaimSense tables, then atomically swaps into place and clears stale WAL/SHM files.
    """
    backup_path = Path(backup_path).resolve()
    target_db_path = Path(target_db_path).resolve()

    if not backup_path.exists():
        print(f"[ERROR] Backup archive not found: {backup_path}", file=sys.stderr)
        return False

    if not verify_backup_checksum(backup_path):
        return False

    with tempfile.TemporaryDirectory(prefix="cs_restore_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        plain_source = backup_path
        if backup_path.name.endswith(".enc"):
            pw = (passphrase or os.getenv("BACKUP_ENCRYPTION_KEY", "")).strip()
            if not pw:
                print("[ERROR] Passphrase required to decrypt backup archive.", file=sys.stderr)
                return False
            plain_source = tmp_root / "decrypted_restore.db"
            try:
                decrypt_backup_file(backup_path, plain_source, pw)
            except Exception as exc:
                print(f"[ERROR] {exc}", file=sys.stderr)
                return False

        if not verify_backup(plain_source, required_tables=required_tables):
            return False

        target_db_path.parent.mkdir(parents=True, exist_ok=True)
        if create_safety_backup and target_db_path.exists() and target_db_path.stat().st_size > 0:
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            safety_path = target_db_path.with_name(f"{target_db_path.stem}.pre_restore_{ts}.db")
            try:
                old_conn = sqlite3.connect(str(target_db_path), timeout=15.0)
                saf_conn = sqlite3.connect(str(safety_path))
                try:
                    with saf_conn:
                        old_conn.backup(saf_conn, pages=100, sleep=0.01)
                finally:
                    saf_conn.close()
                    old_conn.close()
                print(f"[SAFETY] Saved pre-restore snapshot: {safety_path}")
            except Exception as exc:
                print(f"[ERROR] Pre-restore safety snapshot failed: {exc}", file=sys.stderr)
                return False

        staged_target = target_db_path.with_name(f".{target_db_path.name}.restore_tmp")
        staged_target.unlink(missing_ok=True)
        try:
            src_conn = sqlite3.connect(str(plain_source))
            dst_conn = sqlite3.connect(str(staged_target))
            try:
                with dst_conn:
                    src_conn.backup(dst_conn, pages=100, sleep=0.01)
            finally:
                dst_conn.close()
                src_conn.close()

            if not verify_backup(staged_target, required_tables=required_tables):
                staged_target.unlink(missing_ok=True)
                return False

            # Clear stale WAL/SHM sidecars before swapping the verified snapshot into place
            for suffix in ("-wal", "-shm"):
                sidecar = Path(f"{target_db_path}{suffix}")
                sidecar.unlink(missing_ok=True)

            staged_target.replace(target_db_path)
            return verify_backup(target_db_path, required_tables=required_tables)
        except Exception as exc:
            staged_target.unlink(missing_ok=True)
            print(f"[ERROR] Restore execution failed: {exc}", file=sys.stderr)
            return False


def resolve_default_db_path() -> str:
    """Resolves the configured SQLite database path via DATABASE_PATH env var or backend.config.Config."""
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    env_db = os.getenv("DATABASE_PATH", "").strip()
    if env_db:
        p = Path(env_db)
        return str(p if p.is_absolute() else (project_root / p))
    try:
        from backend.config import Config
        return str(Config.DATABASE_PATH)
    except Exception:
        return str(project_root / "data" / "claimsense.db")


def main():
    default_db = resolve_default_db_path()
    parser = argparse.ArgumentParser(description="ClaimSense AI SQLite Online Backup & Restore Utility")
    parser.add_argument(
        "--db",
        type=str,
        default=default_db,
        help=f"Path to SQLite database (default: {default_db})",
    )
    parser.add_argument(
        "--dest",
        type=str,
        default="backups",
        help="Destination directory for backup archives (default: backups)",
    )
    parser.add_argument(
        "--retention-days",
        type=int,
        default=int(os.getenv("BACKUP_RETENTION_DAYS", "30")),
        help="Number of days to retain backups (default: 30, 0 to disable)",
    )
    parser.add_argument(
        "--encrypt",
        action="store_true",
        help="Encrypt backup archive with AES-256 using BACKUP_ENCRYPTION_KEY (or --passphrase-env)",
    )
    parser.add_argument(
        "--passphrase-env",
        type=str,
        default="BACKUP_ENCRYPTION_KEY",
        help="Environment variable containing backup encryption/decryption passphrase",
    )
    parser.add_argument(
        "--verify",
        type=str,
        default=None,
        help="Verify checksum and SQLite integrity of a specific backup archive file",
    )
    parser.add_argument(
        "--restore",
        type=str,
        default=None,
        help="Restore a verified backup archive file (.db or .db.enc) to --target (or --db)",
    )
    parser.add_argument(
        "--target",
        type=str,
        default=None,
        help="Target database path for --restore (defaults to --db)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow --restore to overwrite an existing database (creates a pre-restore safety snapshot)",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Run automated backups repeatedly every --interval-hours hours",
    )
    parser.add_argument(
        "--interval-hours",
        type=float,
        default=24.0,
        help="Backup interval in hours when --loop is set (default: 24)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate backup process without writing files",
    )

    args = parser.parse_args()
    passphrase = os.getenv(args.passphrase_env, "").strip() or None
    project_root = Path(__file__).resolve().parent.parent

    if args.verify:
        verify_path = Path(args.verify)
        if not verify_path.is_absolute():
            verify_path = project_root / verify_path
        success = verify_backup(verify_path, passphrase=passphrase)
        sys.exit(0 if success else 1)

    if args.restore:
        src_archive = Path(args.restore)
        if not src_archive.is_absolute():
            src_archive = project_root / src_archive
        target_raw = args.target or args.db
        target_path = Path(target_raw)
        if not target_path.is_absolute():
            target_path = project_root / target_path

        if target_path.exists() and target_path.stat().st_size > 0 and not args.force:
            print(
                f"[ERROR] Target database already exists: {target_path}. Pass --force to overwrite safely.",
                file=sys.stderr,
            )
            sys.exit(2)

        ok = restore_sqlite_database(
            backup_path=src_archive,
            target_db_path=target_path,
            passphrase=passphrase,
            create_safety_backup=True,
        )
        sys.exit(0 if ok else 1)

    db_path = project_root / args.db if not Path(args.db).is_absolute() else Path(args.db)
    dest_path = project_root / args.dest if not Path(args.dest).is_absolute() else Path(args.dest)

    while True:
        success, bpath, _ = backup_sqlite_database(
            source_db_path=db_path,
            backup_dir=dest_path,
            retention_days=args.retention_days,
            dry_run=args.dry_run,
            encrypt=args.encrypt,
            passphrase=passphrase,
        )
        if success and bpath and not args.dry_run:
            verify_backup(bpath, passphrase=passphrase)

        if not args.loop:
            sys.exit(0 if success else 1)

        sleep_seconds = max(60.0, float(args.interval_hours) * 3600.0)
        time.sleep(sleep_seconds)


if __name__ == "__main__":
    main()
