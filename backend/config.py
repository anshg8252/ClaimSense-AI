"""Configuration module for ClaimSense AI backend (Hardened)."""
import os
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit
from dotenv import load_dotenv

# Base directory is project root
BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env from project root if it exists
load_dotenv(BASE_DIR / ".env")

KNOWN_INSECURE_SECRETS = {
    "claimsense-ai-dev-secret-key-change-in-production",
    "dev-insecure-secret-key-claimsense-ai-local-only",
    "secret",
    "secret_key",
    "changeme",
    "dev",
    "12345",
    "test",
    "password",
}

KNOWN_INSECURE_REDIS_PASSWORDS = {
    "changeme",
    "change-me",
    "change-me-strong-redis-password",
    "password",
    "redis",
    "secret",
    "test",
    "12345",
}


def build_authenticated_redis_url(redis_url: str, redis_password: str = "") -> str:
    """Injects URL-encoded `redis_password` into `redis_url` when no password is already present."""
    clean_url = (redis_url or "").strip()
    clean_pw = (redis_password or "").strip()
    if not clean_url or not clean_pw:
        return clean_url
    try:
        parsed = urlsplit(clean_url)
        if parsed.password is not None:
            return clean_url
        host = parsed.hostname or "localhost"
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = f":{parsed.port}" if parsed.port else ""
        username = quote(parsed.username, safe="") if parsed.username else ""
        encoded_pw = quote(clean_pw, safe="")
        netloc = f"{username}:{encoded_pw}@{host}{port}"
        return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment))
    except Exception:
        return clean_url


class Config:
    """Base application configuration with environment security controls."""

    KNOWN_INSECURE_SECRETS = KNOWN_INSECURE_SECRETS
    KNOWN_INSECURE_REDIS_PASSWORDS = KNOWN_INSECURE_REDIS_PASSWORDS

    # Project paths
    BASE_DIR = BASE_DIR
    BACKEND_DIR = BASE_DIR / "backend"
    FRONTEND_DIR = BASE_DIR / "frontend"
    UPLOAD_FOLDER = BASE_DIR / os.getenv("UPLOAD_FOLDER", "uploads")
    REPORTS_FOLDER = BASE_DIR / os.getenv("REPORTS_FOLDER", "reports")
    BACKUP_FOLDER = BASE_DIR / os.getenv("BACKUP_FOLDER", "backups")
    DATA_FOLDER = BASE_DIR / "data"

    # Environment & Debug settings
    FLASK_ENV = os.getenv("FLASK_ENV", "development").strip().lower()
    _raw_debug = os.getenv("FLASK_DEBUG", "True").strip().lower() in ("true", "1", "yes")
    DEBUG = False if FLASK_ENV == "production" else _raw_debug
    IS_PRODUCTION = (FLASK_ENV == "production" or not DEBUG)

    # Server binding settings
    HOST = os.getenv("HOST", "127.0.0.1").strip()
    try:
        PORT = int(os.getenv("PORT", 5000))
        if not (1 <= PORT <= 65535):
            raise ValueError()
    except (ValueError, TypeError):
        PORT = 5000

    # Secret Key enforcement
    _raw_secret = os.getenv("SECRET_KEY", "").strip()
    if IS_PRODUCTION:
        if not _raw_secret or _raw_secret in KNOWN_INSECURE_SECRETS or len(_raw_secret) < 16:
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: A strong, unique SECRET_KEY (minimum 16 characters) "
                "must be configured in the environment for production operation. Refusing to start with "
                "missing, weak, or default secret."
            )
        SECRET_KEY = _raw_secret
    else:
        SECRET_KEY = _raw_secret if _raw_secret else "dev-insecure-secret-key-claimsense-ai-local-only"

    # CORS Allowed Origins
    CORS_ALLOWED_ORIGINS = os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://127.0.0.1:5000,http://localhost:5000,http://127.0.0.1:5001,http://localhost:5001",
    )

    # Upload constraints
    try:
        MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", 16 * 1024 * 1024))
        if MAX_CONTENT_LENGTH <= 0:
            raise ValueError()
    except (ValueError, TypeError):
        MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB default

    try:
        MAX_IMAGE_PIXELS = int(os.getenv("MAX_IMAGE_PIXELS", 25_000_000))
        if MAX_IMAGE_PIXELS <= 0:
            raise ValueError()
    except (ValueError, TypeError):
        MAX_IMAGE_PIXELS = 25_000_000  # ~25 MP cap to block decompression bombs

    ALLOWED_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "docx"}

    # Database Configuration
    DATABASE_PATH = BASE_DIR / os.getenv("DATABASE_PATH", "data/claimsense.db")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", f"sqlite:///{DATABASE_PATH.as_posix()}")

    # Session & Cookie Security
    try:
        PERMANENT_SESSION_LIFETIME_MINUTES = int(
            os.getenv("PERMANENT_SESSION_LIFETIME_MINUTES", 480)
        )
        if PERMANENT_SESSION_LIFETIME_MINUTES <= 0:
            raise ValueError()
    except (ValueError, TypeError):
        PERMANENT_SESSION_LIFETIME_MINUTES = 480

    PERMANENT_SESSION_LIFETIME = timedelta(minutes=PERMANENT_SESSION_LIFETIME_MINUTES)
    SESSION_REFRESH_EACH_REQUEST = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    _raw_cookie_secure = os.getenv("SESSION_COOKIE_SECURE", "").strip().lower()
    SESSION_COOKIE_SECURE = (
        _raw_cookie_secure in ("true", "1", "yes")
        if _raw_cookie_secure
        else IS_PRODUCTION  # Enforce HTTPS-only cookie transmission in production by default
    )

    # CSRF Security
    WTF_CSRF_ENABLED = True
    WTF_CSRF_CHECK_DEFAULT = True

    # Rate Limiting
    RATELIMIT_ENABLED = True
    RATELIMIT_STORAGE_URI = "memory://"

    # Risk thresholds
    try:
        RISK_THRESHOLD_LOW = int(os.getenv("RISK_THRESHOLD_LOW", 30))
    except (ValueError, TypeError):
        RISK_THRESHOLD_LOW = 30

    try:
        RISK_THRESHOLD_MEDIUM = int(os.getenv("RISK_THRESHOLD_MEDIUM", 60))
    except (ValueError, TypeError):
        RISK_THRESHOLD_MEDIUM = 60

    # LLM Settings (Placeholder for Phase 9)
    LLM_PROVIDER = os.getenv("LLM_PROVIDER", "mock")
    LLM_API_KEY = os.getenv("LLM_API_KEY", "")

    # Phase 5 / Vehicle Damage Detection Model Configuration
    DAMAGE_MODEL_PATH = os.getenv("DAMAGE_MODEL_PATH", "models/cardd4000/yolov8s_best.pt").strip()
    DAMAGE_MODEL_DEVICE = os.getenv("DAMAGE_MODEL_DEVICE", "cpu").strip() or "cpu"

    # Phase 12: Asynchronous Task Queue & Worker Configuration
    # Runtime constraint: Supported async execution uses a single application process
    # with ThreadedTaskBroker; enqueue coordination relies on process-local locking
    # (threading.RLock) and is not safe for multi-process or distributed Redis workers.
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "").strip()
    _RAW_REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0").strip()
    REDIS_URL = build_authenticated_redis_url(_RAW_REDIS_URL, REDIS_PASSWORD)
    ASYNC_PROCESSING_ENABLED = os.getenv("ASYNC_PROCESSING_ENABLED", "false").strip().lower() in ("true", "1", "yes")
    QUEUE_BROKER_TYPE = os.getenv("QUEUE_BROKER_TYPE", "auto").strip().lower()  # auto, redis, threaded (single-process prototype)

    # Backup retention & encryption
    try:
        BACKUP_RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "30"))
    except (ValueError, TypeError):
        BACKUP_RETENTION_DAYS = 30
    try:
        TASK_MAX_RETRIES = int(os.getenv("TASK_MAX_RETRIES", "3"))
    except (ValueError, TypeError):
        TASK_MAX_RETRIES = 3
    try:
        TASK_TIMEOUT_SECONDS = int(os.getenv("TASK_TIMEOUT_SECONDS", "300"))
    except (ValueError, TypeError):
        TASK_TIMEOUT_SECONDS = 300

    @classmethod
    def ensure_directories(cls):
        """Ensure necessary runtime directories exist."""
        cls.UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
        cls.REPORTS_FOLDER.mkdir(parents=True, exist_ok=True)
        cls.BACKUP_FOLDER.mkdir(parents=True, exist_ok=True)
        cls.DATA_FOLDER.mkdir(parents=True, exist_ok=True)
        cls.DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
