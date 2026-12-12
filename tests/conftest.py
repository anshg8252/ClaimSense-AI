"""Pytest global session isolation guard for ClaimSense AI tests.

Ensures no test import, app factory call, WSGI entrypoint import, or CLI worker
call can initialize or mutate the checkout's live SQLite database specified by `.env`.
"""
import shutil
import tempfile
from pathlib import Path

import pytest

from backend.config import Config
from backend.database.db import close_engine

_SESSION_ISOLATED_DIR = Path(tempfile.mkdtemp(prefix="claimsense_pytest_isolated_"))
_ORIG_DB_PATH = Config.DATABASE_PATH
_ORIG_DB_URI = Config.SQLALCHEMY_DATABASE_URI
_ORIG_UPLOAD_FOLDER = Config.UPLOAD_FOLDER
_ORIG_REPORTS_FOLDER = Config.REPORTS_FOLDER
_ORIG_DATA_FOLDER = Config.DATA_FOLDER

# Apply isolated session-level defaults immediately upon conftest import
Config.DATA_FOLDER = _SESSION_ISOLATED_DIR / "data"
Config.DATABASE_PATH = Config.DATA_FOLDER / "pytest_session_default.db"
Config.SQLALCHEMY_DATABASE_URI = f"sqlite:///{Config.DATABASE_PATH.as_posix()}"
Config.UPLOAD_FOLDER = _SESSION_ISOLATED_DIR / "uploads"
Config.REPORTS_FOLDER = _SESSION_ISOLATED_DIR / "reports"
Config.DATA_FOLDER.mkdir(parents=True, exist_ok=True)
Config.UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
Config.REPORTS_FOLDER.mkdir(parents=True, exist_ok=True)


@pytest.fixture(scope="session", autouse=True)
def _isolate_session_storage_and_cleanup():
    """Restores Config attributes and disposes session temp directory after pytest finishes."""
    try:
        yield
    finally:
        close_engine()
        Config.DATABASE_PATH = _ORIG_DB_PATH
        Config.SQLALCHEMY_DATABASE_URI = _ORIG_DB_URI
        Config.UPLOAD_FOLDER = _ORIG_UPLOAD_FOLDER
        Config.REPORTS_FOLDER = _ORIG_REPORTS_FOLDER
        Config.DATA_FOLDER = _ORIG_DATA_FOLDER
        shutil.rmtree(_SESSION_ISOLATED_DIR, ignore_errors=True)
