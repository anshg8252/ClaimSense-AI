"""Database connection, session management, and schema initialization for ClaimSense AI."""

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator, Optional

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session, scoped_session

from backend.database.models import (
    Base,
    User,
    Claim,
    Document,
    ClaimImage,
    VehicleDamageAnalysis,
    VehicleDamageDetection,
    ClaimVerificationRun,
    VerificationFinding,
    Report,
    ProcessingTask,
)
from backend.utils.logger import setup_logger

logger = setup_logger("claimsense.database")

_engine: Optional[Engine] = None
_SessionFactory: Optional[sessionmaker] = None
_scoped_session: Optional[scoped_session] = None
<<<<<<< HEAD
_schema_initialized: bool = False
=======
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable foreign key constraints, busy timeout, and optional WAL mode on SQLite connections."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        if os.getenv("SQLITE_WAL_MODE", "false").strip().lower() in ("true", "1", "yes"):
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    finally:
        cursor.close()


<<<<<<< HEAD
def is_database_initialized() -> bool:
    """Returns True only when the database engine, session factory, and schema migrations are ready."""
    return bool(_schema_initialized and _engine is not None and _SessionFactory is not None)


def verify_database_schema(engine: Engine) -> None:
    """Verify all required ORM tables exist without executing DDL statements."""
    expected_tables = set(Base.metadata.tables.keys())
    with engine.connect() as conn:
        existing_tables = set(inspect(conn).get_table_names())
    missing_tables = sorted(expected_tables - existing_tables)
    if missing_tables:
        raise RuntimeError(
            f"Database schema is incomplete; missing required tables: {', '.join(missing_tables)}"
        )


@contextmanager
def _atomic_migration_connection(engine: Engine):
    """Yields a connection inside an atomic DDL transaction (BEGIN IMMEDIATE on SQLite)."""
    if engine.dialect.name == "sqlite":
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.exec_driver_sql("COMMIT")
            except Exception:
                try:
                    conn.exec_driver_sql("ROLLBACK")
                except Exception:
                    pass
                raise
    else:
        with engine.begin() as conn:
            yield conn


def init_database(db_uri: str, create_schema: bool = True) -> Engine:
    """Initializes SQLAlchemy engine, session maker, and creates/verifies all tables."""
    global _engine, _SessionFactory, _scoped_session, _schema_initialized

    if _scoped_session is not None:
        _scoped_session.remove()
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None
    _scoped_session = None
    _schema_initialized = False
=======
def init_database(db_uri: str) -> Engine:
    """Initializes SQLAlchemy engine, session maker, and creates all tables."""
    global _engine, _SessionFactory, _scoped_session
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89

    connect_args = {}
    if db_uri.startswith("sqlite"):
        connect_args["check_same_thread"] = False

<<<<<<< HEAD
    engine = create_engine(
=======
    _engine = create_engine(
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89
        db_uri,
        connect_args=connect_args,
        echo=False,
    )
<<<<<<< HEAD

    try:
        if create_schema:
            with _atomic_migration_connection(engine) as conn:
                Base.metadata.create_all(bind=conn)
            _ensure_schema_migrations(engine)
        else:
            verify_database_schema(engine)
    except Exception:
        engine.dispose()
        raise

    _engine = engine
    _SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    _scoped_session = scoped_session(_SessionFactory)
    _schema_initialized = True
    logger.info(f"Initialized database schema with URI: {db_uri} (create_schema={create_schema})")
    return engine


def _ensure_schema_migrations(engine: Engine) -> None:
    """Apply compatibility migrations atomically for existing SQLite databases."""
    try:
        with _atomic_migration_connection(engine) as conn:
            inspector = inspect(conn)
            table_names = set(inspector.get_table_names())

            if "claims" in table_names:
                claim_columns = {col["name"] for col in inspector.get_columns("claims")}
                claims_migrations = {
                    "incident_location": "VARCHAR(256)",
                    "final_verdict": "VARCHAR(32)",
                    "decision_reason": "TEXT",
                    "fraud_risk_level": "VARCHAR(32)",
                    "decision_timestamp": "DATETIME",
                    "verdict_details": "TEXT",
                }
                for col_name, ddl in claims_migrations.items():
                    if col_name not in claim_columns:
                        conn.execute(text(f"ALTER TABLE claims ADD COLUMN {col_name} {ddl}"))

            if "extracted_information" in table_names:
                columns = {column["name"] for column in inspector.get_columns("extracted_information")}
                migrations = {
                    "field_status": "VARCHAR(32)",
                    "source_filename": "VARCHAR(255)",
                    "page_number": "INTEGER",
                    "extraction_method": "VARCHAR(64)",
                    "supporting_text": "TEXT",
                    "confidence_score": "FLOAT",
                    "error_message": "TEXT",
                    "evaluation_metadata": "TEXT",
                }
                for name, ddl in migrations.items():
                    if name not in columns:
                        conn.execute(text(f"ALTER TABLE extracted_information ADD COLUMN {name} {ddl}"))

            if "vehicle_damage_analyses" in table_names:
                v_cols = {col["name"] for col in inspector.get_columns("vehicle_damage_analyses")}
                v_migrations = {
                    "image_hash": "VARCHAR(64)",
                    "image_path": "VARCHAR(512)",
                    "original_image_path": "VARCHAR(512) DEFAULT ''",
                    "annotated_image_path": "VARCHAR(512)",
                    "model_name": "VARCHAR(64) DEFAULT 'YOLOv8n-CarDD'",
                    "model_version": "VARCHAR(32) DEFAULT 'v1.0'",
                    "detection_method": "VARCHAR(64) DEFAULT 'YOLOv8'",
                    "model_available": "BOOLEAN DEFAULT 1",
                    "opencv_observations": "TEXT",
                    "total_detections": "INTEGER DEFAULT 0",
                    "total_damages_detected": "INTEGER DEFAULT 0",
                    "damage_categories": "TEXT",
                    "detected_categories": "TEXT",
                    "highest_confidence": "FLOAT DEFAULT 0.0",
                    "max_confidence": "FLOAT DEFAULT 0.0",
                    "average_confidence": "FLOAT DEFAULT 0.0",
                    "analysis_status": "VARCHAR(32) DEFAULT 'completed'",
                    "processing_time_ms": "FLOAT DEFAULT 0.0",
                    "inference_time_ms": "FLOAT DEFAULT 0.0",
                    "device": "VARCHAR(32) DEFAULT 'cpu'",
                }
                for col_name, ddl in v_migrations.items():
                    if col_name not in v_cols:
                        conn.execute(text(f"ALTER TABLE vehicle_damage_analyses ADD COLUMN {col_name} {ddl}"))

            if "claim_verification_runs" in table_names:
                cvr_cols = {col["name"] for col in inspector.get_columns("claim_verification_runs")}
                if "evaluated_rules_count" in cvr_cols:
                    # Table has legacy schema with NOT NULL constraints on legacy columns.
                    # Recreate table cleanly with modern schema and copy over historical rows.
=======
    _SessionFactory = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
    _scoped_session = scoped_session(_SessionFactory)

    # Create tables
    Base.metadata.create_all(bind=_engine)
    _ensure_schema_migrations(_engine)
    logger.info(f"Initialized database schema with URI: {db_uri}")
    return _engine


def _ensure_schema_migrations(engine: Engine) -> None:
    """Apply compatibility migrations for existing SQLite databases."""
    try:
        inspector = inspect(engine)
        table_names = set(inspector.get_table_names())

        if "claims" in table_names:
            claim_columns = {col["name"] for col in inspector.get_columns("claims")}
            if "incident_location" not in claim_columns:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE claims ADD COLUMN incident_location VARCHAR(256)"))

        if "extracted_information" in table_names:
            columns = {column["name"] for column in inspector.get_columns("extracted_information")}
            migrations = {
                "field_status": "VARCHAR(32)",
                "source_filename": "VARCHAR(255)",
                "page_number": "INTEGER",
                "extraction_method": "VARCHAR(64)",
                "supporting_text": "TEXT",
                "confidence_score": "FLOAT",
                "error_message": "TEXT",
                "evaluation_metadata": "TEXT",
            }
            for name, ddl in migrations.items():
                if name not in columns:
                    with engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE extracted_information ADD COLUMN {name} {ddl}"))

        if "vehicle_damage_analyses" in table_names:
            v_cols = {col["name"] for col in inspector.get_columns("vehicle_damage_analyses")}
            v_migrations = {
                "image_hash": "VARCHAR(64)",
                "image_path": "VARCHAR(512)",
                "original_image_path": "VARCHAR(512) DEFAULT ''",
                "annotated_image_path": "VARCHAR(512)",
                "model_name": "VARCHAR(64) DEFAULT 'YOLOv8n-CarDD'",
                "model_version": "VARCHAR(32) DEFAULT 'v1.0'",
                "detection_method": "VARCHAR(64) DEFAULT 'YOLOv8'",
                "model_available": "BOOLEAN DEFAULT 1",
                "opencv_observations": "TEXT",
                "total_detections": "INTEGER DEFAULT 0",
                "total_damages_detected": "INTEGER DEFAULT 0",
                "damage_categories": "TEXT",
                "detected_categories": "TEXT",
                "highest_confidence": "FLOAT DEFAULT 0.0",
                "max_confidence": "FLOAT DEFAULT 0.0",
                "average_confidence": "FLOAT DEFAULT 0.0",
                "analysis_status": "VARCHAR(32) DEFAULT 'completed'",
                "processing_time_ms": "FLOAT DEFAULT 0.0",
                "inference_time_ms": "FLOAT DEFAULT 0.0",
                "device": "VARCHAR(32) DEFAULT 'cpu'",
            }
            for col_name, ddl in v_migrations.items():
                if col_name not in v_cols:
                    with engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE vehicle_damage_analyses ADD COLUMN {col_name} {ddl}"))

        if "claim_verification_runs" in table_names:
            cvr_cols = {col["name"] for col in inspector.get_columns("claim_verification_runs")}
            if "evaluated_rules_count" in cvr_cols:
                # Table has legacy schema with NOT NULL constraints on legacy columns.
                # Recreate table cleanly with modern schema and copy over historical rows.
                with engine.begin() as conn:
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89
                    conn.execute(text("""
                        CREATE TABLE IF NOT EXISTS claim_verification_runs_migrated (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            run_id VARCHAR(64),
                            claim_id VARCHAR(32) NOT NULL,
                            engine_version VARCHAR(32) NOT NULL DEFAULT '1.0.0',
                            overall_status VARCHAR(32) NOT NULL DEFAULT 'CONSISTENT',
                            consistency_score FLOAT NOT NULL DEFAULT 100.0,
                            total_comparisons INTEGER NOT NULL DEFAULT 0,
                            matched_comparisons INTEGER NOT NULL DEFAULT 0,
                            mismatched_comparisons INTEGER NOT NULL DEFAULT 0,
                            missing_evidence_count INTEGER NOT NULL DEFAULT 0,
                            inconclusive_count INTEGER NOT NULL DEFAULT 0,
                            high_severity_count INTEGER NOT NULL DEFAULT 0,
                            critical_severity_count INTEGER NOT NULL DEFAULT 0,
                            summary TEXT,
                            recommendations TEXT,
                            processing_status VARCHAR(32) NOT NULL DEFAULT 'completed',
                            processing_time_ms FLOAT,
                            created_at DATETIME NOT NULL,
                            updated_at DATETIME,
                            FOREIGN KEY(claim_id) REFERENCES claims(claim_id)
                        )
                    """))
                    conn.execute(text("""
                        INSERT INTO claim_verification_runs_migrated (
                            id, run_id, claim_id, engine_version, overall_status, consistency_score,
                            total_comparisons, matched_comparisons, mismatched_comparisons,
                            missing_evidence_count, inconclusive_count, high_severity_count, critical_severity_count,
                            created_at, updated_at
                        )
                        SELECT 
                            id, 
                            run_id, 
                            claim_id, 
                            COALESCE(engine_version, '1.0.0'), 
                            overall_status, 
                            consistency_score,
                            COALESCE(total_comparisons, evaluated_rules_count, 0),
                            COALESCE(matched_comparisons, matching_rules_count, 0),
                            COALESCE(mismatched_comparisons, mismatching_rules_count, 0),
                            COALESCE(missing_evidence_count, missing_rules_count, 0),
                            COALESCE(inconclusive_count, unverified_rules_count, 0),
                            COALESCE(high_severity_count, 0),
                            0,
                            created_at,
                            created_at
                        FROM claim_verification_runs
                    """))
                    conn.execute(text("DROP TABLE claim_verification_runs"))
                    conn.execute(text("ALTER TABLE claim_verification_runs_migrated RENAME TO claim_verification_runs"))
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_claim_verification_runs_claim_id ON claim_verification_runs (claim_id)"))
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_claim_verification_runs_run_id ON claim_verification_runs (run_id)"))
<<<<<<< HEAD
                else:
                    cvr_migrations = {
                        "run_id": "VARCHAR(64)",
                        "total_comparisons": "INTEGER DEFAULT 0",
                        "matched_comparisons": "INTEGER DEFAULT 0",
                        "mismatched_comparisons": "INTEGER DEFAULT 0",
                        "missing_evidence_count": "INTEGER DEFAULT 0",
                        "inconclusive_count": "INTEGER DEFAULT 0",
                        "critical_severity_count": "INTEGER DEFAULT 0",
                        "summary": "TEXT",
                        "recommendations": "TEXT",
                        "processing_status": "VARCHAR(32) DEFAULT 'completed'",
                        "processing_time_ms": "FLOAT",
                        "updated_at": "DATETIME",
                    }
                    for col_name, ddl in cvr_migrations.items():
                        if col_name not in cvr_cols:
                            conn.execute(text(f"ALTER TABLE claim_verification_runs ADD COLUMN {col_name} {ddl}"))

            if "reports" in table_names:
                reports_cols = {col["name"] for col in inspector.get_columns("reports")}
                reports_migrations = {
                    "report_type": "VARCHAR(32) DEFAULT 'VERIFICATION_AUDIT'",
                    "file_hash": "VARCHAR(64)",
                    "file_size_bytes": "INTEGER",
                    "generated_by": "INTEGER REFERENCES users(id)",
                    "status": "VARCHAR(32) DEFAULT 'ACTIVE'",
                }
                for col_name, ddl in reports_migrations.items():
                    if col_name not in reports_cols:
                        conn.execute(text(f"ALTER TABLE reports ADD COLUMN {col_name} {ddl}"))

            if "processing_tasks" not in table_names:
                ProcessingTask.__table__.create(bind=conn, checkfirst=True)
                logger.info("Created 'processing_tasks' table via schema migration.")
            else:
                pt_cols = {col["name"] for col in inspector.get_columns("processing_tasks")}
                pt_migrations = {
                    "user_id": "INTEGER REFERENCES users(id)",
                    "task_type": "VARCHAR(64) DEFAULT 'CLAIM_PIPELINE'",
                    "current_stage": "VARCHAR(64) DEFAULT 'INTAKE'",
                    "progress_percent": "INTEGER DEFAULT 0",
                    "retry_count": "INTEGER DEFAULT 0",
                    "max_retries": "INTEGER DEFAULT 3",
                    "error_code": "VARCHAR(64)",
                    "error_message": "TEXT",
                    "result_metadata": "TEXT",
                    "worker_id": "VARCHAR(64)",
                    "started_at": "DATETIME",
                    "completed_at": "DATETIME",
                    "updated_at": "DATETIME",
                }
                for col_name, ddl in pt_migrations.items():
                    if col_name not in pt_cols:
                        conn.execute(text(f"ALTER TABLE processing_tasks ADD COLUMN {col_name} {ddl}"))

    except Exception as exc:
        logger.exception("Schema migration failed; database initialization cannot continue.")
        raise RuntimeError("Database schema migration failed.") from exc
=======
            else:
                cvr_migrations = {
                    "run_id": "VARCHAR(64)",
                    "total_comparisons": "INTEGER DEFAULT 0",
                    "matched_comparisons": "INTEGER DEFAULT 0",
                    "mismatched_comparisons": "INTEGER DEFAULT 0",
                    "missing_evidence_count": "INTEGER DEFAULT 0",
                    "inconclusive_count": "INTEGER DEFAULT 0",
                    "critical_severity_count": "INTEGER DEFAULT 0",
                    "summary": "TEXT",
                    "recommendations": "TEXT",
                    "processing_status": "VARCHAR(32) DEFAULT 'completed'",
                    "processing_time_ms": "FLOAT",
                    "updated_at": "DATETIME",
                }
                for col_name, ddl in cvr_migrations.items():
                    if col_name not in cvr_cols:
                        with engine.begin() as conn:
                            conn.execute(text(f"ALTER TABLE claim_verification_runs ADD COLUMN {col_name} {ddl}"))

        if "reports" in table_names:
            reports_cols = {col["name"] for col in inspector.get_columns("reports")}
            reports_migrations = {
                "report_type": "VARCHAR(32) DEFAULT 'VERIFICATION_AUDIT'",
                "file_hash": "VARCHAR(64)",
                "file_size_bytes": "INTEGER",
                "generated_by": "INTEGER REFERENCES users(id)",
                "status": "VARCHAR(32) DEFAULT 'ACTIVE'",
            }
            for col_name, ddl in reports_migrations.items():
                if col_name not in reports_cols:
                    with engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE reports ADD COLUMN {col_name} {ddl}"))

        if "processing_tasks" not in table_names:
            ProcessingTask.__table__.create(bind=engine, checkfirst=True)
            logger.info("Created 'processing_tasks' table via schema migration.")
        else:
            pt_cols = {col["name"] for col in inspector.get_columns("processing_tasks")}
            pt_migrations = {
                "user_id": "INTEGER REFERENCES users(id)",
                "task_type": "VARCHAR(64) DEFAULT 'CLAIM_PIPELINE'",
                "current_stage": "VARCHAR(64) DEFAULT 'INTAKE'",
                "progress_percent": "INTEGER DEFAULT 0",
                "retry_count": "INTEGER DEFAULT 0",
                "max_retries": "INTEGER DEFAULT 3",
                "error_code": "VARCHAR(64)",
                "error_message": "TEXT",
                "result_metadata": "TEXT",
                "worker_id": "VARCHAR(64)",
                "started_at": "DATETIME",
                "completed_at": "DATETIME",
                "updated_at": "DATETIME",
            }
            for col_name, ddl in pt_migrations.items():
                if col_name not in pt_cols:
                    with engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE processing_tasks ADD COLUMN {col_name} {ddl}"))

    except Exception as exc:
        logger.warning(f"Schema migration check skipped or failed: {exc}")
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89


def get_engine() -> Engine:
    """Returns the current database engine."""
    global _engine
    if _engine is None:
        raise RuntimeError("Database engine has not been initialized. Call init_database() first.")
    return _engine


def close_engine():
    """Disposes engine and closes active connections, releasing file locks."""
<<<<<<< HEAD
    global _engine, _SessionFactory, _scoped_session, _schema_initialized
    _schema_initialized = False
=======
    global _engine, _SessionFactory, _scoped_session
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89
    if _scoped_session is not None:
        try:
            _scoped_session.remove()
        except Exception:
            pass
    if _engine is not None:
        try:
            _engine.dispose()
        except Exception:
            pass
<<<<<<< HEAD
    _scoped_session = None
    _SessionFactory = None
    _engine = None
=======
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89


@contextmanager
def get_db_session() -> Generator[Session, None, None]:
    """Context manager for scoped database sessions with automatic commit/rollback."""
    global _SessionFactory
    if _SessionFactory is None:
        raise RuntimeError("Database session factory has not been initialized. Call init_database() first.")
    session: Session = _SessionFactory()
    try:
        yield session
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.error(f"Database session rolled back due to error: {exc}")
        raise
    finally:
        session.close()


def migrate_existing_claims_from_disk(upload_dir: Path) -> int:
    """Scans the uploads directory for legacy metadata.json files and ingests them into SQLite.

    Guarantees zero data loss from Phase 2 while populating the database.
    """
    if not upload_dir.exists():
        return 0

    migrated_count = 0
    with get_db_session() as session:
        for claim_path in upload_dir.iterdir():
            if not claim_path.is_dir():
                continue

            metadata_file = claim_path / "metadata.json"
            if not metadata_file.exists():
                continue

            try:
                with open(metadata_file, "r", encoding="utf-8") as f:
                    meta = json.load(f)

                claim_id = meta.get("claim_id", claim_path.name)

                # Check if already in SQLite
                existing = session.query(Claim).filter_by(claim_id=claim_id).first()
                if existing:
                    continue

                # Parse created_at
                created_at_str = meta.get("created_at")
                created_at = datetime.now(timezone.utc)
                if created_at_str:
                    try:
                        created_at = datetime.fromisoformat(created_at_str)
                    except Exception:
                        pass

                # Create Claim record
                claim = Claim(
                    claim_id=claim_id,
                    user_id=meta.get("user_id"),
                    claimant_name=meta.get("claimant_name", "Unknown Claimant"),
                    policy_number=meta.get("policy_number", "UNKNOWN"),
                    vehicle_number=meta.get("vehicle_number", "UNKNOWN"),
                    accident_date=meta.get("accident_date", "UNKNOWN"),
                    claim_description=meta.get("claim_description", ""),
                    status=meta.get("status", "SUBMITTED"),
                    created_at=created_at,
                    updated_at=created_at,
                )
                session.add(claim)
                session.flush()

                # Ingest Document and Image records from metadata files dict
                files_dict = meta.get("files", {})
                type_map = {
                    "policy_document": "POLICY_DOCUMENT",
                    "claim_form": "CLAIM_FORM",
                    "invoice_document": "INVOICE",
                }

                for file_key, info in files_dict.items():
                    if not isinstance(info, dict):
                        continue
                    original_name = info.get("original_name", file_key)
                    saved_as = info.get("saved_as", file_key)
                    rel_path = info.get("relative_path", "")
                    size_bytes = info.get("size_bytes", 0)
                    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else ""

                    if file_key == "vehicle_image":
                        claim_img = ClaimImage(
                            claim_id=claim_id,
                            image_type="VEHICLE_ACCIDENT",
                            file_path=rel_path,
                            original_filename=original_name,
                            stored_filename=saved_as,
                            file_extension=ext,
                            file_size=size_bytes,
                            created_at=created_at,
                        )
                        session.add(claim_img)
                    else:
                        doc_type = type_map.get(file_key, "OTHER")
                        doc = Document(
                            claim_id=claim_id,
                            document_type=doc_type,
                            file_path=rel_path,
                            original_filename=original_name,
                            stored_filename=saved_as,
                            file_extension=ext,
                            file_size=size_bytes,
                            created_at=created_at,
                        )
                        session.add(doc)

                migrated_count += 1
                logger.info(f"Successfully migrated legacy claim {claim_id} into SQLite database.")

            except Exception as e:
                logger.error(f"Failed to migrate claim from {metadata_file}: {e}")

    return migrated_count
