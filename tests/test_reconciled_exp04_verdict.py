"""Reconciliation integration tests for EXP-04 YOLOv8s + Final Claim Verdict Engine.

Covers:
1. Locked Decision A: STATUS_POTENTIAL_DISCREPANCY + HIGH severity -> MANUAL_REVIEW (never NOT_ACCEPTED).
2. Consistency of Decision A across API, DB persistence, PDF receipt/dossier, and frontend VM rendering.
3. Locked Decision B: Per-class dict confidence thresholds remain deferred (scalar conf preserved).
4. Additive database schema migration on an isolated disposable legacy SQLite DB.
5. Phase 12 async execute_claim_processing_pipeline ordering: verify_claim() persists verdict before freeze_report().
6. Negative async ordering guard: freeze_report() is skipped when verification/verdict is absent.
7. Benchmark separation & model identity: YOLOv8s-CarDD (CarDD-4000) vs legacy YOLOv8n-CarDD (CarDD-300).
8. Legacy YOLOv8n checkpoint compatibility, missing/corrupt checkpoint OpenCV fallback, and invalid upload rejection.
"""

import io
import json
import sqlite3
import subprocess
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from sqlalchemy import create_engine, inspect

from tests.fixtures import get_sample_vehicle_image_path

from backend.app import create_app
from backend.config import Config
import backend.database.db as database
from backend.database.db import _ensure_schema_migrations, get_db_session
from backend.database.models import (
    Claim,
    ClaimImage,
    ClaimNLPAnalysis,
    ClaimVerificationRun,
    Document,
    ExtractedInformation,
    Report,
    User,
    VehicleDamageAnalysis,
    VerificationFinding,
)
from backend.services.receipt import (
    generate_claim_receipt_pdf,
    generate_document_intelligence_report_pdf,
    get_active_frozen_report,
)
from backend.services.tasks.claim_tasks import execute_claim_processing_pipeline
from backend.services.verification.rules import (
    OVERALL_REVIEW_REQUIRED,
    SEVERITY_HIGH,
    STATUS_MATCH,
    STATUS_MISMATCH,
    STATUS_POTENTIAL_DISCREPANCY,
)
from backend.services.verification.verdict import (
    FinalVerdictEngine,
    VERDICT_MANUAL_REVIEW,
    VERDICT_NOT_ACCEPTED,
)
from backend.services.vision.damage_detector import VehicleDamageDetector
from backend.services.vision.evaluation import get_model_evaluation_metrics


@pytest.fixture
def reconciled_app(tmp_path, monkeypatch):
    """Isolated Flask app with disposable DB, uploads, and reports directories."""
    db_file = tmp_path / "reconciled_test.db"
    upload_dir = tmp_path / "uploads"
    reports_dir = tmp_path / "reports"
    upload_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(Config, "DATABASE_PATH", db_file)
    monkeypatch.setattr(Config, "SQLALCHEMY_DATABASE_URI", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setattr(Config, "UPLOAD_FOLDER", upload_dir)
    monkeypatch.setattr(Config, "REPORTS_FOLDER", reports_dir)

    app = create_app()
    app.config["TESTING"] = True
    app.config["WTF_CSRF_ENABLED"] = False

    with get_db_session() as db:
        owner = User(username="rec_owner", email="rec_owner@example.com", full_name="Reconcile Owner", role="user")
        owner.set_password("StrongPass!123")
        db.add(owner)
        db.commit()
        owner_id = owner.id

    app.config["REC_OWNER_ID"] = owner_id
    yield app


def _login(client, user_id: int, username: str = "rec_owner", role: str = "user"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = username
        sess["role"] = role


def _seed_discrepancy_claim(claim_id: str, user_id: int, with_vehicle_photo_file: bool = False, upload_dir: Path | None = None):
    with get_db_session() as db:
        claim = Claim(
            claim_id=claim_id,
            user_id=user_id,
            policy_number="POL-DEC-A-100",
            claimant_name="Rohan Verma",
            vehicle_number="DL01CD9988",
            accident_date="2026-11-22",
            claim_description="Front bumper impact caused a dent.",
            status="SUBMITTED",
        )
        db.add(claim)
        db.flush()

        for dtype, fname in [
            ("POLICY_DOCUMENT", "policy.pdf"),
            ("CLAIM_FORM", "claim_form.pdf"),
            ("INVOICE", "invoice.pdf"),
        ]:
            db.add(
                Document(
                    claim_id=claim_id,
                    document_type=dtype,
                    original_filename=fname,
                    stored_filename=f"{claim_id}_{fname}",
                    file_path=f"{claim_id}/{fname}",
                    file_extension=".pdf",
                    file_size=1024,
                )
            )

        db.add_all([
            ExtractedInformation(
                claim_id=claim_id, field_name="policy_number", field_value="POL-DEC-A-100",
                confidence_score=0.98, source="policy_document", source_filename="policy.pdf", field_status="extracted",
            ),
            ExtractedInformation(
                claim_id=claim_id, field_name="claimant_name", field_value="Rohan Verma",
                confidence_score=0.96, source="claim_form", source_filename="claim_form.pdf", field_status="extracted",
            ),
            ExtractedInformation(
                claim_id=claim_id, field_name="vehicle_number", field_value="DL01CD9988",
                confidence_score=0.96, source="policy_document", source_filename="policy.pdf", field_status="extracted",
            ),
            ExtractedInformation(
                claim_id=claim_id, field_name="accident_date", field_value="2026-11-22",
                confidence_score=0.95, source="claim_form", source_filename="claim_form.pdf", field_status="extracted",
            ),
            ExtractedInformation(
                claim_id=claim_id, field_name="total_amount", field_value="22000",
                confidence_score=0.95, source="invoice", source_filename="invoice.pdf", field_status="extracted",
            ),
        ])

        img_rel = f"{claim_id}/vehicle.jpg"
        if with_vehicle_photo_file and upload_dir is not None:
            claim_dir = upload_dir / claim_id
            claim_dir.mkdir(parents=True, exist_ok=True)
            img_path = claim_dir / "vehicle.jpg"
            Image.new("RGB", (640, 480), color=(110, 120, 130)).save(img_path, format="JPEG")

        img = ClaimImage(
            claim_id=claim_id,
            original_filename="vehicle.jpg",
            stored_filename=f"{claim_id}_vehicle.jpg",
            file_path=img_rel,
            file_extension=".jpg",
            file_size=2048,
            image_type="VEHICLE_ACCIDENT",
        )
        db.add(img)
        db.flush()

        db.add(
            VehicleDamageAnalysis(
                claim_id=claim_id,
                image_id=img.image_id,
                analysis_status="completed",
                detection_method="yolov8_cardd",
                model_name="YOLOv8s-CarDD",
                total_detections=1,
                highest_confidence=0.89,
                average_confidence=0.89,
            )
        )
        db.add(
            ClaimNLPAnalysis(
                claim_id=claim_id,
                original_narrative="Front bumper impact caused a dent.",
                accident_type="Vehicle Collision",
                accident_type_confidence=0.91,
                damage_descriptions=json.dumps([
                    {"component": "front bumper", "damage_type": "dent", "spatial_region": "front"},
                ]),
                processing_status="completed",
            )
        )
        db.commit()


# ---------------------------------------------------------------------------
# 1. Locked Business Decision A: POTENTIAL_DISCREPANCY + HIGH -> MANUAL_REVIEW
# ---------------------------------------------------------------------------

def test_locked_decision_a_potential_discrepancy_high_routes_to_manual_review():
    """STATUS_POTENTIAL_DISCREPANCY with HIGH severity MUST produce MANUAL_REVIEW, not NOT_ACCEPTED."""
    findings = [
        {
            "comparison_id": "C-POL",
            "field_name": "Policy Number",
            "source_a": "claim_form",
            "source_b": "policy_document",
            "comparison_status": STATUS_MATCH,
            "severity": "LOW",
            "explanation": "Policy number matched.",
        },
        {
            "comparison_id": "C-DAMAGE",
            "field_name": "Reported Damage",
            "source_a": "narrative",
            "source_b": "vision_analysis",
            "comparison_status": STATUS_POTENTIAL_DISCREPANCY,
            "severity": SEVERITY_HIGH,
            "explanation": "Invoice lists rear quarter panel repair while vision detected front bumper dent; requires human review.",
        },
    ]
    verif_summary = {
        "overall_status": OVERALL_REVIEW_REQUIRED,
        "consistency_score": 68.0,
        "evidence_coverage_percentage": 100.0,
        "total_comparisons": 2,
        "matched_comparisons": 1,
        "mismatched_comparisons": 0,
        "missing_evidence_count": 0,
        "inconclusive_count": 1,
        "high_severity_count": 1,
        "findings": findings,
    }
    res = FinalVerdictEngine.evaluate(
        verification_result=verif_summary,
        risk_assessment={"risk_level": "HIGH", "risk_score": 78, "reasons": ["Potential high-severity discrepancy"]},
        claim_record={
            "claim_id": "CLM-20261211-DECA",
            "documents": [
                {"document_type": "POLICY_DOCUMENT"},
                {"document_type": "CLAIM_FORM"},
                {"document_type": "INVOICE"},
            ],
            "images": [{"image_id": 1}],
        },
        extracted_doc_rows=[
            {"field_name": "policy_number", "field_value": "POL-1", "status": "extracted", "source": "policy_document"},
            {"field_name": "claimant_name", "field_value": "Rohan Verma", "status": "extracted", "source": "claim_form"},
            {"field_name": "total_amount", "field_value": "22000", "status": "extracted", "source": "invoice"},
        ],
        vision_analysis={"analysis_status": "completed", "total_detections": 1},
    )

    assert res["final_verdict"] == VERDICT_MANUAL_REVIEW
    assert res["manual_review_required"] is True
    assert res["failed_checks"] == []
    assert any("Reported Damage" in item["check"] for item in res["inconclusive_checks"])
    assert len(res["manual_review_remarks"]) >= 1
    assert any("rear quarter panel" in r.lower() or "inconclusive" in r.lower() or "manual" in r.lower() for r in res["manual_review_remarks"])
    assert "confirmed fraud" not in res["decision_reason"].lower()


def test_confirmed_high_mismatch_plus_potential_discrepancy_stays_not_accepted():
    """Confirmed HIGH MISMATCH still triggers NOT_ACCEPTED even when a potential discrepancy also exists."""
    findings = [
        {
            "field_name": "Policy Number",
            "comparison_status": STATUS_MISMATCH,
            "severity": SEVERITY_HIGH,
            "explanation": "Policy mismatch POL-A vs POL-B.",
        },
        {
            "field_name": "Claimed Damage",
            "comparison_status": STATUS_POTENTIAL_DISCREPANCY,
            "severity": SEVERITY_HIGH,
            "explanation": "Possible discrepancy needing adjuster inspection.",
        },
    ]
    res = FinalVerdictEngine.evaluate(
        verification_result={
            "overall_status": OVERALL_REVIEW_REQUIRED,
            "consistency_score": 30.0,
            "total_comparisons": 2,
            "matched_comparisons": 0,
            "mismatched_comparisons": 1,
            "missing_evidence_count": 0,
            "inconclusive_count": 1,
            "high_severity_count": 2,
            "findings": findings,
        },
        risk_assessment={"risk_level": "HIGH", "risk_score": 85},
        claim_record={
            "claim_id": "CLM-20261211-CONF",
            "documents": [{"document_type": "POLICY_DOCUMENT"}, {"document_type": "CLAIM_FORM"}, {"document_type": "INVOICE"}],
            "images": [{"image_id": 1}],
        },
        extracted_doc_rows=[
            {"field_name": "policy_number", "field_value": "POL-A", "status": "extracted", "source": "policy_document"},
            {"field_name": "claimant_name", "field_value": "Rohan Verma", "status": "extracted", "source": "claim_form"},
            {"field_name": "total_amount", "field_value": "22000", "status": "extracted", "source": "invoice"},
        ],
        vision_analysis={"analysis_status": "completed", "total_detections": 1},
    )
    assert res["final_verdict"] == VERDICT_NOT_ACCEPTED
    assert len(res["failed_checks"]) == 1
    assert any(item["check"] == "Claimed Damage" for item in res["inconclusive_checks"])


def test_decision_a_consistent_across_api_pdf_and_ui(reconciled_app):
    """Persist a POTENTIAL_DISCREPANCY + HIGH verification run and confirm API, PDF & UI show MANUAL_REVIEW."""
    import pymupdf

    claim_id = "CLM-20261211-9010"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id)

    with get_db_session() as db:
        run = ClaimVerificationRun(
            claim_id=claim_id,
            overall_status=OVERALL_REVIEW_REQUIRED,
            consistency_score=72.5,
            total_comparisons=2,
            matched_comparisons=1,
            mismatched_comparisons=0,
            missing_evidence_count=0,
            inconclusive_count=1,
            high_severity_count=1,
            summary=json.dumps({"message": "Potential discrepancy flagged for review.", "evidence_coverage_percentage": 100.0}),
            recommendations=json.dumps(["Inspect rear bumper documentation."]),
            processing_status="completed",
        )
        db.add(run)
        db.flush()
        db.add_all([
            VerificationFinding(
                run_id=run.id, claim_id=claim_id, comparison_id="POL-CHK",
                source_a="claim_form", source_b="policy_document",
                field_name="Policy Number", original_value_a="POL-DEC-A-100", original_value_b="POL-DEC-A-100",
                normalized_value_a="POL-DEC-A-100", normalized_value_b="POL-DEC-A-100",
                comparison_status=STATUS_MATCH, severity="LOW", explanation="Policy matched.",
            ),
            VerificationFinding(
                run_id=run.id, claim_id=claim_id, comparison_id="DMG-POT-1",
                source_a="narrative", source_b="vision",
                field_name="Damage Scope", original_value_a="dent", original_value_b="unconfirmed_panel",
                comparison_status=STATUS_POTENTIAL_DISCREPANCY, severity=SEVERITY_HIGH,
                explanation="Unconfirmed panel discrepancy requires adjuster sign-off.",
            ),
        ])
        db.commit()

    client = reconciled_app.test_client()
    _login(client, owner_id)

    post_res = client.post(f"/api/claims/{claim_id}/verdict", json={"force": True})
    assert post_res.status_code == 200
    verdict = post_res.get_json()["verdict"]
    assert verdict["final_verdict"] == VERDICT_MANUAL_REVIEW

    get_res = client.get(f"/api/claims/{claim_id}/verdict")
    assert get_res.status_code == 200
    assert get_res.get_json()["final_verdict"] == VERDICT_MANUAL_REVIEW

    # Verify PDF receipt & document report display MANUAL REVIEW
    claim_data = client.get(f"/api/claims/{claim_id}").get_json()["data"]
    receipt_pdf = generate_claim_receipt_pdf(claim_data)
    report_pdf = generate_document_intelligence_report_pdf(claim_dict=claim_data, include_phase7=False)
    for pdf_bytes in (receipt_pdf, report_pdf):
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        txt = "\n".join(p.get_text("text") for p in doc)
        doc.close()
        assert "MANUAL REVIEW" in txt

    # Verify frontend JS renders MANUAL REVIEW
    node_bin = shutil.which("node")
    if node_bin:
        js_text = (Path(__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
        s_idx = js_text.index("function renderFinalVerdict(verdictData)")
        e_idx = js_text.index("// PHASE 7: Cross-Source Verification Logic", s_idx)
        fn_src = js_text[s_idx:e_idx]
        script = """
const vm = require('vm');
const mk = (id) => ({ id, className: '', textContent: '', innerHTML: '', style: { display: '' } });
const ids = ['modal-header-verdict-badge','final-verdict-panel','verdict-headline-text','verdict-status-badge','verdict-risk-badge','verdict-decision-reason','verdict-summary-chips','verdict-checks-grid','verdict-passed-container','verdict-passed-list','verdict-failed-container','verdict-failed-list','verdict-inconclusive-container','verdict-inconclusive-list','verdict-remarks-box','verdict-remarks-text','verdict-timestamp'];
const els = Object.fromEntries(ids.map(i => [i, mk(i)]));
const sb = {
    finalVerdictPanel: els['final-verdict-panel'], modalHeaderVerdictBadge: els['modal-header-verdict-badge'],
    verdictHeadlineText: els['verdict-headline-text'], verdictStatusBadge: els['verdict-status-badge'],
    verdictRiskBadge: els['verdict-risk-badge'], verdictDecisionReason: els['verdict-decision-reason'],
    verdictSummaryChips: els['verdict-summary-chips'], verdictChecksGrid: els['verdict-checks-grid'],
    verdictPassedContainer: els['verdict-passed-container'], verdictPassedList: els['verdict-passed-list'],
    verdictFailedContainer: els['verdict-failed-container'], verdictFailedList: els['verdict-failed-list'],
    verdictInconclusiveContainer: els['verdict-inconclusive-container'], verdictInconclusiveList: els['verdict-inconclusive-list'],
    verdictRemarksBox: els['verdict-remarks-box'], verdictRemarksText: els['verdict-remarks-text'],
    verdictTimestampEl: els['verdict-timestamp'], escapeHtml: s => String(s),
};
vm.createContext(sb);
vm.runInContext(process.argv[1], sb);
sb.renderFinalVerdict(JSON.parse(process.argv[2]));
if (els['verdict-status-badge'].textContent !== 'MANUAL REVIEW') throw new Error('Expected MANUAL REVIEW');
if (!els['final-verdict-panel'].className.includes('verdict-manual-review')) throw new Error('Wrong class');
console.log('DECISION_A_UI_OK');
"""
        proc = subprocess.run([node_bin, "-e", script, fn_src, json.dumps(verdict)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr or proc.stdout
        assert "DECISION_A_UI_OK" in proc.stdout


# ---------------------------------------------------------------------------
# 2. Locked Business Decision B: Per-Class Thresholds Remain Deferred
# ---------------------------------------------------------------------------

def test_locked_decision_b_scalar_thresholds_preserved():
    """Confirm EXP-04 uses scalar conf=0.15 / iou=0.45 while Phase 9.20 _resolve_conf_thresholds remains intact."""
    import inspect as py_inspect
    from backend.services.vision.service import process_claim_damage_detection

    assert hasattr(VehicleDamageDetector, "_resolve_conf_thresholds")
    sig = py_inspect.signature(VehicleDamageDetector.detect_damage)
    assert isinstance(sig.parameters["conf_threshold"].default, float)
    assert sig.parameters["conf_threshold"].default == pytest.approx(0.15)
    assert isinstance(sig.parameters["iou_threshold"].default, float)
    assert sig.parameters["iou_threshold"].default == pytest.approx(0.45)

    svc_sig = py_inspect.signature(process_claim_damage_detection)
    assert isinstance(svc_sig.parameters["conf_threshold"].default, float)
    assert svc_sig.parameters["conf_threshold"].default == pytest.approx(0.15)

    detector = VehicleDamageDetector.get_production_singleton()
    base_conf, effective, is_per_class = detector._resolve_conf_thresholds(0.15)
    assert is_per_class is False
    assert base_conf == pytest.approx(0.15)
    assert len(effective) == 6
    assert all(val == pytest.approx(0.15) for val in effective.values())


# ---------------------------------------------------------------------------
# 3. Additive Database Migration on Disposable Legacy DB
# ---------------------------------------------------------------------------

def test_additive_database_migration_preserves_legacy_claims(tmp_path, monkeypatch):
    """Existing pre-verdict DB gains the 5 Claim verdict columns without losing rows."""
    legacy_db = tmp_path / "legacy_pre_verdict.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute("""
        CREATE TABLE claims (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            claim_id VARCHAR(32) NOT NULL UNIQUE,
            user_id INTEGER,
            claimant_name VARCHAR(120) NOT NULL,
            policy_number VARCHAR(64) NOT NULL,
            vehicle_number VARCHAR(32) NOT NULL,
            accident_date VARCHAR(32) NOT NULL,
            claim_description TEXT NOT NULL,
            status VARCHAR(32) NOT NULL DEFAULT 'SUBMITTED',
            created_at DATETIME,
            updated_at DATETIME
        )
    """)
    conn.execute("""
        INSERT INTO claims (claim_id, claimant_name, policy_number, vehicle_number, accident_date, claim_description, status)
        VALUES ('CLM-20261101-LEG1', 'Legacy User', 'POL-LEG-1', 'MH01AA1111', '2026-11-01', 'Minor scratch.', 'VERIFIED')
    """)
    conn.commit()
    conn.close()

    engine = create_engine(f"sqlite:///{legacy_db.as_posix()}")
    _ensure_schema_migrations(engine)

    cols = {c["name"] for c in inspect(engine).get_columns("claims")}
    for expected_col in ("final_verdict", "decision_reason", "fraud_risk_level", "decision_timestamp", "verdict_details"):
        assert expected_col in cols

    conn = sqlite3.connect(legacy_db)
    row = conn.execute("SELECT claim_id, final_verdict FROM claims WHERE claim_id = 'CLM-20261101-LEG1'").fetchone()
    conn.close()
    assert row == ("CLM-20261101-LEG1", None)
    engine.dispose()


def test_database_initialization_fails_closed_on_schema_migration_error(tmp_path, monkeypatch):
    """Failed migrations must not leave a database engine available as initialized."""
    def fail_inspection(_engine):
        raise RuntimeError("simulated schema migration failure")

    monkeypatch.setattr(database, "inspect", fail_inspection)

    with pytest.raises(RuntimeError, match="Database schema migration failed"):
        database.init_database(f"sqlite:///{(tmp_path / 'migration_failure.db').as_posix()}")

    with pytest.raises(RuntimeError, match="Database engine has not been initialized"):
        database.get_engine()
    with pytest.raises(RuntimeError, match="Database session factory has not been initialized"):
        with database.get_db_session():
            pass


# ---------------------------------------------------------------------------
# 4. Async Pipeline Ordering: verify_claim() BEFORE freeze_report()
# ---------------------------------------------------------------------------

def test_async_pipeline_freezes_report_only_after_verdict_persistence(reconciled_app):
    """execute_claim_processing_pipeline must persist Final Verdict BEFORE freeze_report()."""
    claim_id = "CLM-20261211-9020"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    upload_dir = Config.UPLOAD_FOLDER
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=upload_dir)

    call_order = []

    from backend.services.verification import ClaimVerificationService
    from backend.services import receipt as receipt_mod

    orig_verify = ClaimVerificationService.verify_claim
    orig_freeze = receipt_mod.freeze_report

    def spy_verify(claim_id=None, force=True, **kwargs):
        out = orig_verify(claim_id=claim_id, force=force)
        call_order.append(("verify_claim", out.get("final_verdict", {}).get("final_verdict")))
        with get_db_session() as db:
            c = db.query(Claim).filter_by(claim_id=claim_id).first()
            assert c.final_verdict is not None, "Verdict must already be persisted inside verify_claim"
        return out

    def spy_freeze(**kwargs):
        call_order.append(("freeze_report", None))
        with get_db_session() as db:
            c = db.query(Claim).filter_by(claim_id=kwargs["claim_id"]).first()
            assert c.final_verdict is not None, "freeze_report called before final_verdict persisted!"
        return orig_freeze(**kwargs)

    with patch("backend.services.verification.ClaimVerificationService.verify_claim", side_effect=spy_verify), \
         patch("backend.services.tasks.claim_tasks.freeze_report", side_effect=spy_freeze):
        res = execute_claim_processing_pipeline(claim_id)

    assert res["success"] is True
    assert res["summary"]["verification_success"] is True
    assert res["summary"]["final_verdict"] in ("ACCEPTED", "NOT_ACCEPTED", "MANUAL_REVIEW")
    assert res["summary"]["report_frozen"] is True
    assert [c[0] for c in call_order] == ["verify_claim", "freeze_report"]

    frozen = get_active_frozen_report(claim_id)
    assert frozen is not None
    assert Path(frozen["report_path"]).exists()

    import pymupdf
    doc = pymupdf.open(frozen["report_path"])
    pdf_txt = "\n".join(p.get_text("text") for p in doc)
    doc.close()
    assert "Final Claim Verdict and Decision Summary" in pdf_txt
    assert res["summary"]["final_verdict"] in pdf_txt


def test_async_pipeline_does_not_freeze_when_verdict_missing(reconciled_app):
    """If Stage 4 fails to produce a final_verdict, freeze_report() must NOT run."""
    claim_id = "CLM-20261211-9021"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    with patch("backend.services.verification.ClaimVerificationService.verify_claim", side_effect=RuntimeError("verif boom")), \
         patch("backend.services.tasks.claim_tasks.freeze_report") as mock_freeze:
        res = execute_claim_processing_pipeline(claim_id)

    assert res["success"] is True
    assert res["summary"].get("verification_success") is False
    assert bool(res["summary"].get("report_frozen")) is False
    mock_freeze.assert_not_called()


# ---------------------------------------------------------------------------
# 5. Benchmark Separation, Legacy YOLOv8n Compatibility & Error Handling
# ---------------------------------------------------------------------------

def test_benchmark_provenance_separation(reconciled_app):
    """Verify CarDD-4000 EXP-04 metrics vs Historical Phase 5 CarDD-300 metrics remain separated."""
    hist = get_model_evaluation_metrics()
    assert hist["status"] == "evaluated"
    assert hist["num_test_images"] == 45

    exp04 = get_model_evaluation_metrics(model_name="YOLOv8s-CarDD")
    assert exp04["status"] == "evaluated"
    assert exp04["num_test_images"] == 374
    assert exp04["overall_metrics"]["precision"] == pytest.approx(0.80637, abs=1e-4)
    assert exp04["overall_metrics"]["map50"] == pytest.approx(0.71350, abs=1e-4)

    client = reconciled_app.test_client()
    _login(client, reconciled_app.config["REC_OWNER_ID"])
    vs = client.get("/api/vision/status")
    assert vs.status_code == 200
    data = vs.get_json()
    assert data["model_name"] == "YOLOv8s-CarDD"
    assert data["model_architecture"] == "YOLOv8s"
    assert data["dataset"] == "CarDD-4000"
    assert data["evaluation_metrics"]["precision"] == pytest.approx(0.80637, abs=1e-4)


def test_legacy_yolov8n_and_missing_checkpoint_fallback(tmp_path, monkeypatch):
    """Verify legacy yolov8n_best.pt compatibility and missing/corrupt fallback safety."""
    repo_root = Path(__file__).resolve().parent.parent
    yolov8n_ckpt = repo_root / "models" / "cardd4000" / "yolov8n_best.pt"
    if yolov8n_ckpt.exists():
        legacy_det = VehicleDamageDetector(model_path=yolov8n_ckpt, device="cpu")
        assert legacy_det.is_model_available() is True
        assert legacy_det.model_name == "YOLOv8n-CarDD"
        assert legacy_det.model_architecture == "YOLOv8n"

    corrupt_path = tmp_path / "corrupt.pt"
    corrupt_path.write_bytes(b"not_a_valid_pytorch_checkpoint")
    corrupt_det = VehicleDamageDetector(model_path=corrupt_path, device="cpu")
    assert corrupt_det.is_model_available() is False
    assert corrupt_det.detection_method == "opencv_traditional_cv"
    assert corrupt_det.model_name == "OpenCV-Vision-Fallback"

    monkeypatch.setattr(Config, "BASE_DIR", tmp_path)
    monkeypatch.setenv("DAMAGE_MODEL_PATH", str(tmp_path / "does_not_exist.pt"))
    missing_det = VehicleDamageDetector(model_path=tmp_path / "does_not_exist.pt", device="cpu")
    assert missing_det.is_model_available() is False
    assert missing_det.detection_method == "opencv_traditional_cv"
    assert missing_det.model_name == "OpenCV-Vision-Fallback"


def test_invalid_claim_upload_rejected(reconciled_app):
    """Invalid or empty upload on claim intake must be rejected cleanly with HTTP 400."""
    client = reconciled_app.test_client()
    _login(client, reconciled_app.config["REC_OWNER_ID"])
    res = client.post(
        "/api/claims",
        data={
            "claimant_name": "Test User",
            "policy_number": "POL-INV-1",
            "vehicle_number": "MH01AB1234",
            "accident_date": "2026-11-22",
            "claim_description": "Invalid image upload test.",
            "vehicle_image": (io.BytesIO(b""), "empty.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert res.status_code == 400


# ---------------------------------------------------------------------------
# 6. Audit Findings F-01 to F-06 Regression Tests
# ---------------------------------------------------------------------------

def test_f01_verify_claim_reuses_unchanged_but_re_evaluates_newer_evidence(reconciled_app):
    """F-01: verify_claim(force=False) is idempotent when unchanged, but re-evaluates newer evidence."""
    from datetime import datetime, timedelta, timezone
    from backend.services.verification import ClaimVerificationService

    claim_id = "CLM-20261211-F01A"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    first = ClaimVerificationService.verify_claim(claim_id=claim_id, force=False)
    second = ClaimVerificationService.verify_claim(claim_id=claim_id, force=False)
    assert first["id"] == second["id"]

    with get_db_session() as db:
        img = db.query(ClaimImage).filter_by(claim_id=claim_id).first()
        run_rec = db.query(ClaimVerificationRun).filter_by(id=first["id"]).first()
        future_ts = (run_rec.created_at + timedelta(seconds=10)) if run_rec and run_rec.created_at else datetime.now(timezone.utc)
        db.add(
            VehicleDamageAnalysis(
                claim_id=claim_id,
                image_id=img.image_id,
                analysis_status="completed",
                detection_method="yolov8_cardd",
                model_name="YOLOv8s-CarDD",
                total_detections=2,
                highest_confidence=0.92,
                average_confidence=0.88,
                created_at=future_ts,
            )
        )
        db.commit()

    third = ClaimVerificationService.verify_claim(claim_id=claim_id, force=False)
    assert third["id"] > first["id"]


def test_f01_replace_image_and_retry_task_invalidate_stale_verdict_and_reports(reconciled_app):
    """F-01 & F-05: Image replacement & /retry-task supersede stale reports and clear stale verdicts."""
    from backend.database.models import ProcessingTask
    from backend.services.receipt import freeze_report
    from backend.services.verification import ClaimVerificationService

    claim_id = "CLM-20261211-F01B"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    ClaimVerificationService.verify_claim(claim_id=claim_id, force=True)
    frozen = freeze_report(
        claim_id=claim_id,
        user_id=owner_id,
        report_type="VERIFICATION_AUDIT",
        upload_root=Config.UPLOAD_FOLDER,
        reports_root=Config.REPORTS_FOLDER,
    )
    assert frozen is not None
    old_rep_id = frozen["id"]

    client = reconciled_app.test_client()
    _login(client, owner_id)

    repo_root = Path(__file__).resolve().parent.parent
    real_img_bytes = get_sample_vehicle_image_path(repo_root).read_bytes()

    rep_res = client.post(
        f"/api/claims/{claim_id}/replace-image",
        data={"vehicle_image": (io.BytesIO(real_img_bytes), "replacement_real.jpg")},
        content_type="multipart/form-data",
    )
    assert rep_res.status_code == 200
    assert rep_res.get_json()["success"] is True

    # Prior report must be superseded and stale verdict cleared until re-verified
    with get_db_session() as db:
        c = db.query(Claim).filter_by(claim_id=claim_id).first()
        old_rep = db.query(Report).filter_by(id=old_rep_id).first()
        assert c.final_verdict is None
        assert old_rep.status == "SUPERSEDED"

    # /report must stream fresh report (not stale snapshot)
    pdf_res = client.get(f"/api/claims/{claim_id}/document-report")
    assert pdf_res.status_code == 200
    assert pdf_res.headers.get("X-Report-Source") == "dynamic-stream"

    # Re-evaluate verdict cleanly and re-test /retry-task behavior
    re_eval = client.post(f"/api/claims/{claim_id}/verdict", json={})
    assert re_eval.status_code == 200
    assert re_eval.get_json()["has_verdict"] is True

    # If an active PROCESSING task exists, /retry-task preserves active idempotency without wiping active run
    with get_db_session() as db:
        db.add(
            ProcessingTask(
                task_id="task-active-f01",
                claim_id=claim_id,
                user_id=owner_id,
                status="PROCESSING",
                current_stage="DAMAGE_ANALYSIS",
                progress_percent=50,
            )
        )
        db.commit()

    active_retry = client.post(f"/api/claims/{claim_id}/retry-task")
    assert active_retry.status_code == 202
    assert active_retry.get_json()["task_id"] == "task-active-f01"
    with get_db_session() as db:
        c_active = db.query(Claim).filter_by(claim_id=claim_id).first()
        assert c_active.final_verdict is not None

    # Mark active task FAILED -> now /retry-task creates a new task & invalidates stale verdict
    with get_db_session() as db:
        t_rec = db.query(ProcessingTask).filter_by(task_id="task-active-f01").first()
        t_rec.status = "FAILED"
        db.commit()

    with patch("backend.services.queue.manager.ThreadedTaskBroker.enqueue", return_value=True):
        retry_res = client.post(f"/api/claims/{claim_id}/retry-task")
    assert retry_res.status_code == 202
    assert retry_res.get_json()["task_id"] != "task-active-f01"
    with get_db_session() as db:
        c_retried = db.query(Claim).filter_by(claim_id=claim_id).first()
        assert c_retried.final_verdict is None


def test_f02_freeze_report_separates_upload_root_and_reports_root(reconciled_app):
    """F-02: /freeze-report stores PDFs in REPORTS_FOLDER while loading evidence images from UPLOAD_FOLDER."""
    import shutil as py_shutil
    from backend.services.receipt import freeze_report

    claim_id = "CLM-20261211-F02A"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    upload_dir = Config.UPLOAD_FOLDER
    reports_dir = Config.REPORTS_FOLDER

    repo_root = Path(__file__).resolve().parent.parent
    real_img_src = get_sample_vehicle_image_path(repo_root)
    claim_img_dir = upload_dir / claim_id / "images"
    claim_img_dir.mkdir(parents=True, exist_ok=True)
    img_dest = claim_img_dir / "front_real.jpg"
    py_shutil.copyfile(real_img_src, img_dest)

    with get_db_session() as db:
        db.add(
            Claim(
                claim_id=claim_id,
                user_id=owner_id,
                policy_number="POL-F02-100",
                claimant_name="Aditi Rao",
                vehicle_number="KA01EF4321",
                accident_date="2026-11-23",
                claim_description="Front bumper crack.",
                status="SUBMITTED",
            )
        )
        db.flush()
        db.add(
            ClaimImage(
                claim_id=claim_id,
                original_filename="front_real.jpg",
                stored_filename="front_real.jpg",
                file_path=f"{claim_id}/images/front_real.jpg",
                file_extension=".jpg",
                file_size=img_dest.stat().st_size,
                image_type="VEHICLE_ACCIDENT",
            )
        )
        db.commit()

    client = reconciled_app.test_client()
    _login(client, owner_id)
    res = client.post(f"/api/claims/{claim_id}/freeze-report")
    assert res.status_code == 201
    rep_meta = res.get_json()["report"]
    saved_path = Path(rep_meta["report_path"]).resolve()
    assert saved_path.exists()
    assert str(saved_path).startswith(str(reports_dir.resolve()))
    assert not str(saved_path).startswith(str(upload_dir.resolve()))

    # Also verify legacy single-arg freeze_report(upload_root=custom_dir) preserves backward compat
    custom_legacy_dir = reports_dir / "legacy_custom"
    legacy_meta = freeze_report(claim_id=claim_id, user_id=owner_id, upload_root=custom_legacy_dir)
    assert legacy_meta is not None
    assert str(Path(legacy_meta["report_path"]).resolve()).startswith(str(custom_legacy_dir.resolve()))


@pytest.mark.parametrize("severity", ["LOW", "MEDIUM", "HIGH", "CRITICAL"])
def test_f03_potential_discrepancy_all_severities_yield_manual_review(severity):
    """F-03: STATUS_POTENTIAL_DISCREPANCY across LOW, MEDIUM, HIGH, and CRITICAL MUST route to MANUAL_REVIEW."""
    findings = [
        {
            "comparison_id": f"CMP-POT-{severity}",
            "field_name": "Estimated Repair Scope",
            "source_a": "invoice",
            "source_b": "vision_analysis",
            "comparison_status": STATUS_POTENTIAL_DISCREPANCY,
            "severity": severity,
            "explanation": f"Uncertain discrepancy ({severity}) requiring manual inspection.",
        }
    ]
    res = FinalVerdictEngine.evaluate(
        verification_result={
            "overall_status": OVERALL_REVIEW_REQUIRED,
            "consistency_score": 72.0,
            "evidence_coverage_percentage": 100.0,
            "total_comparisons": 1,
            "matched_comparisons": 0,
            "mismatched_comparisons": 0,
            "missing_evidence_count": 0,
            "inconclusive_count": 1,
            "high_severity_count": 1 if severity == "HIGH" else 0,
            "critical_severity_count": 1 if severity == "CRITICAL" else 0,
            "findings": findings,
        },
        claim_record={
            "claim_id": f"CLM-20261211-{severity}",
            "documents": [
                {"document_type": "POLICY_DOCUMENT"},
                {"document_type": "CLAIM_FORM"},
                {"document_type": "INVOICE"},
            ],
            "images": [{"image_id": 1}],
        },
        extracted_doc_rows=[
            {"field_name": "policy_number", "field_value": "POL-1", "status": "extracted", "source": "policy_document"},
            {"field_name": "claimant_name", "field_value": "Test User", "status": "extracted", "source": "claim_form"},
            {"field_name": "total_amount", "field_value": "15000", "status": "extracted", "source": "invoice"},
        ],
        vision_analysis={"analysis_status": "completed", "total_detections": 1},
    )

    assert res["final_verdict"] == VERDICT_MANUAL_REVIEW
    assert res["manual_review_required"] is True
    assert res["failed_checks"] == []
    assert any("Estimated Repair Scope" in c["check"] for c in res["inconclusive_checks"])


def test_f04_post_verdict_defaults_to_idempotent_unless_force_true(reconciled_app):
    """F-04: Empty POST /verdict & force=false do not create duplicate runs; force=true re-evaluates."""
    from backend.database.models import RiskAssessment

    claim_id = "CLM-20261211-F04A"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id)

    client = reconciled_app.test_client()
    _login(client, owner_id)

    # First empty POST evaluates because no verdict exists yet
    r1 = client.post(f"/api/claims/{claim_id}/verdict")
    assert r1.status_code == 200
    assert r1.get_json()["has_verdict"] is True
    ts1 = r1.get_json()["verdict"]["decision_timestamp"]

    with get_db_session() as db:
        assert db.query(ClaimVerificationRun).filter_by(claim_id=claim_id).count() == 1
        assert db.query(RiskAssessment).filter_by(claim_id=claim_id).count() == 1

    # Second empty POST must reuse existing run without creating duplicates
    r2 = client.post(f"/api/claims/{claim_id}/verdict")
    assert r2.status_code == 200
    assert r2.get_json()["verdict"]["decision_timestamp"] == ts1

    # Explicit force=false must also reuse existing run
    r3 = client.post(f"/api/claims/{claim_id}/verdict", json={"force": False})
    assert r3.status_code == 200
    assert r3.get_json()["verdict"]["decision_timestamp"] == ts1

    with get_db_session() as db:
        assert db.query(ClaimVerificationRun).filter_by(claim_id=claim_id).count() == 1
        assert db.query(RiskAssessment).filter_by(claim_id=claim_id).count() == 1

    # Explicit force=true executes a fresh run & risk assessment
    r4 = client.post(f"/api/claims/{claim_id}/verdict", json={"force": True})
    assert r4.status_code == 200
    with get_db_session() as db:
        assert db.query(ClaimVerificationRun).filter_by(claim_id=claim_id).count() == 2
        assert db.query(RiskAssessment).filter_by(claim_id=claim_id).count() == 2


def test_f05_stale_snapshot_superseded_and_utc_datetime_checked(reconciled_app):
    """F-05: Verdict update supersedes prior ACTIVE reports and UTC datetime comparison detects stale snapshots."""
    from datetime import datetime, timedelta, timezone
    from backend.services.receipt import freeze_report

    claim_id = "CLM-20261211-F05A"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id)

    client = reconciled_app.test_client()
    _login(client, owner_id)

    assert client.post(f"/api/claims/{claim_id}/verdict", json={"force": True}).status_code == 200
    rep1 = freeze_report(
        claim_id=claim_id,
        user_id=owner_id,
        report_type="VERIFICATION_AUDIT",
        upload_root=Config.UPLOAD_FOLDER,
        reports_root=Config.REPORTS_FOLDER,
    )
    assert rep1 is not None

    # Force a fresh verdict update -> prior snapshot must be marked SUPERSEDED in history
    assert client.post(f"/api/claims/{claim_id}/verdict", json={"force": True}).status_code == 200
    with get_db_session() as db:
        rows = db.query(Report).filter_by(claim_id=claim_id, report_type="VERIFICATION_AUDIT").all()
        assert len(rows) == 1
        assert rows[0].status == "SUPERSEDED"

    # Simulate an un-superseded ACTIVE snapshot whose created_at predates decision_timestamp
    rep2 = freeze_report(
        claim_id=claim_id,
        user_id=owner_id,
        report_type="VERIFICATION_AUDIT",
        upload_root=Config.UPLOAD_FOLDER,
        reports_root=Config.REPORTS_FOLDER,
    )
    assert rep2 is not None
    with get_db_session() as db:
        r_active = db.query(Report).filter_by(id=rep2["id"]).first()
        c_rec = db.query(Claim).filter_by(claim_id=claim_id).first()
        r_active.created_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        c_rec.decision_timestamp = datetime.now(timezone.utc)
        db.commit()

    get_rep = client.get(f"/api/claims/{claim_id}/document-report")
    assert get_rep.status_code == 200
    assert get_rep.headers.get("X-Report-Source") == "dynamic-stream"


def test_f06_benchmark_labels_and_eval_metadata_scope():
    """F-06: UI & evaluation metadata distinguish Static Test Benchmark and batch sizes cleanly."""
    repo_root = Path(__file__).resolve().parent.parent
    html_text = (repo_root / "frontend" / "index.html").read_text(encoding="utf-8")
    js_text = (repo_root / "frontend" / "app.js").read_text(encoding="utf-8")
    eval_json = json.loads((repo_root / "reports" / "cardd4000" / "exp04_evaluation_results.json").read_text(encoding="utf-8"))

    assert "Static Test Benchmark" in html_text
    assert "Static Test Benchmark" in js_text
    assert eval_json["overall_metrics"]["precision"] == pytest.approx(0.80637, abs=1e-5)
    assert eval_json["overall_metrics"]["map50"] == pytest.approx(0.7135, abs=1e-5)
    assert eval_json["latency_metrics"]["batch_size"] == 4
    assert eval_json["batch1_latency_metrics"]["batch_size"] == 1
    assert eval_json["batch1_latency_metrics"]["fps_batch1"] == pytest.approx(23.78, abs=1e-2)


# ---------------------------------------------------------------------------
# 7. F-01 Async Retry Race Condition Tests (Real ThreadedTaskBroker)
# ---------------------------------------------------------------------------

def _seed_completed_claim_with_frozen_report(
    claim_id: str,
    owner_id: int,
    *,
    prior_task_id: str,
    prior_task_status: str = "FAILED",
):
    """Seed a discrepancy claim, run initial verification + freeze_report, and insert a prior ProcessingTask."""
    from backend.database.models import ProcessingTask
    from backend.services.receipt import freeze_report
    from backend.services.verification import ClaimVerificationService

    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)
    ClaimVerificationService.verify_claim(claim_id=claim_id, force=True)
    frozen = freeze_report(
        claim_id=claim_id,
        user_id=owner_id,
        report_type="VERIFICATION_AUDIT",
        upload_root=Config.UPLOAD_FOLDER,
        reports_root=Config.REPORTS_FOLDER,
    )
    assert frozen is not None

    with get_db_session() as db:
        c = db.query(Claim).filter_by(claim_id=claim_id).first()
        assert c.final_verdict is not None
        db.add(
            ProcessingTask(
                task_id=prior_task_id,
                claim_id=claim_id,
                user_id=owner_id,
                status=prior_task_status,
                current_stage="VERIFICATION" if prior_task_status == "FAILED" else "DAMAGE_ANALYSIS",
                progress_percent=100 if prior_task_status == "COMPLETED" else 40,
            )
        )
        db.commit()

    return frozen["id"]


def _wait_for_task_completion(task_id: str, timeout_s: float = 20.0):
    """Poll SQLite until the real ThreadedTaskBroker worker reaches a terminal state."""
    import time
    from backend.database.models import ProcessingTask

    deadline = time.monotonic() + timeout_s
    last_status = None
    while time.monotonic() < deadline:
        with get_db_session() as db:
            rec = db.query(ProcessingTask).filter_by(task_id=task_id).first()
            if rec:
                last_status = rec.status
                if rec.status in ("COMPLETED", "FAILED"):
                    return rec.status
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for task {task_id}; last_status={last_status}")


def test_f01_race_test_a_worker_sees_committed_invalidation_before_execution(reconciled_app, monkeypatch):
    """Test A: Real ThreadedTaskBroker worker sees cleared verdict & SUPERSEDED report BEFORE executing."""
    import threading
    import backend.services.queue.manager as queue_mgr_mod

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    claim_id = "CLM-20261211-RA01"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    old_rep_id = _seed_completed_claim_with_frozen_report(
        claim_id, owner_id, prior_task_id="task-prior-ra01", prior_task_status="FAILED"
    )

    real_pipeline = queue_mgr_mod.execute_claim_processing_pipeline
    worker_entered = threading.Event()
    proceed_gate = threading.Event()
    worker_finished = threading.Event()
    observed = {}

    def barrier_wrapped_pipeline(claim_id: str, task_id: str | None = None, worker_id: str = "worker"):
        try:
            with get_db_session() as db:
                claim_row = db.query(Claim).filter_by(claim_id=claim_id).first()
                old_report = db.query(Report).filter_by(id=old_rep_id).first()
                observed["verdict_at_worker_entry"] = claim_row.final_verdict if claim_row else "MISSING"
                observed["old_report_status_at_worker_entry"] = old_report.status if old_report else "MISSING"
            worker_entered.set()
            assert proceed_gate.wait(timeout=15), "Test gate timed out before releasing worker"
            return real_pipeline(claim_id=claim_id, task_id=task_id, worker_id=worker_id)
        finally:
            worker_finished.set()

    monkeypatch.setattr(queue_mgr_mod, "execute_claim_processing_pipeline", barrier_wrapped_pipeline)

    client = reconciled_app.test_client()
    _login(client, owner_id)
    res = client.post(f"/api/claims/{claim_id}/retry-task")
    assert res.status_code == 202
    new_task_id = res.get_json()["task_id"]

    assert worker_entered.wait(timeout=10), "ThreadedTaskBroker worker did not start"
    assert observed["verdict_at_worker_entry"] is None, "Worker started before Claim.final_verdict was invalidated!"
    assert observed["old_report_status_at_worker_entry"] == "SUPERSEDED", (
        "Worker started before old ACTIVE Report was marked SUPERSEDED!"
    )

    proceed_gate.set()
    assert worker_finished.wait(timeout=20), "Real worker thread did not finish"
    assert _wait_for_task_completion(new_task_id) == "COMPLETED"


def test_f01_race_test_b_new_verdict_and_report_survive_retry(reconciled_app, monkeypatch):
    """Test B: Real worker retry completes and its newly generated final_verdict and ACTIVE report survive."""
    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    claim_id = "CLM-20261211-RB02"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    old_rep_id = _seed_completed_claim_with_frozen_report(
        claim_id, owner_id, prior_task_id="task-prior-rb02", prior_task_status="COMPLETED"
    )

    client = reconciled_app.test_client()
    _login(client, owner_id)
    res = client.post(f"/api/claims/{claim_id}/retry-task")
    assert res.status_code == 202
    payload = res.get_json()
    new_task_id = payload["task_id"]
    assert new_task_id != "task-prior-rb02"

    assert _wait_for_task_completion(new_task_id) == "COMPLETED"

    with get_db_session() as db:
        claim = db.query(Claim).filter_by(claim_id=claim_id).first()
        old_rep = db.query(Report).filter_by(id=old_rep_id).first()
        active_reports = (
            db.query(Report)
            .filter_by(claim_id=claim_id, report_type="VERIFICATION_AUDIT", status="ACTIVE")
            .all()
        )
        assert claim.final_verdict == VERDICT_MANUAL_REVIEW
        assert claim.decision_reason
        assert claim.decision_timestamp is not None
        assert old_rep.status == "SUPERSEDED"
        assert len(active_reports) == 1
        assert active_reports[0].id != old_rep_id
        assert Path(active_reports[0].report_path).exists()


def test_f01_race_test_c_existing_active_task_deduplication(reconciled_app, monkeypatch):
    """Test C: Existing QUEUED/PROCESSING task remains idempotent and does not invalidate verdict or report."""
    from backend.database.models import ProcessingTask

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    for status_name in ("QUEUED", "PROCESSING"):
        claim_id = f"CLM-20261211-RC{status_name[:2]}"
        owner_id = reconciled_app.config["REC_OWNER_ID"]
        active_task_id = f"task-active-{status_name.lower()}"
        old_rep_id = _seed_completed_claim_with_frozen_report(
            claim_id, owner_id, prior_task_id=active_task_id, prior_task_status=status_name
        )

        client = reconciled_app.test_client()
        _login(client, owner_id)
        res = client.post(f"/api/claims/{claim_id}/retry-task")
        assert res.status_code == 202
        body = res.get_json()
        assert body["task_id"] == active_task_id

        with get_db_session() as db:
            tasks = db.query(ProcessingTask).filter_by(claim_id=claim_id).all()
            claim = db.query(Claim).filter_by(claim_id=claim_id).first()
            rep = db.query(Report).filter_by(id=old_rep_id).first()
            assert len(tasks) == 1
            assert claim.final_verdict == VERDICT_MANUAL_REVIEW
            assert rep.status == "ACTIVE"


def test_f01_race_test_d_enqueue_failure_leaves_recoverable_state(reconciled_app, monkeypatch):
    """Test D: Broker enqueue failure returns 503, marks task FAILED, avoids partial locks, and allows recovery."""
    from backend.database.models import ProcessingTask
    from backend.services.queue.manager import queue_manager

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    claim_id = "CLM-20261211-RD04"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    old_rep_id = _seed_completed_claim_with_frozen_report(
        claim_id, owner_id, prior_task_id="task-prior-rd04", prior_task_status="FAILED"
    )

    client = reconciled_app.test_client()
    _login(client, owner_id)

    # 1. Simulate broker returning False
    with patch.object(queue_manager.threaded_broker, "enqueue", return_value=False):
        fail_res_false = client.post(f"/api/claims/{claim_id}/retry-task")
    assert fail_res_false.status_code == 503
    fail_body = fail_res_false.get_json()
    assert fail_body["success"] is False
    assert fail_body["status"] == "failed"
    assert fail_body["retryable"] is True
    failed_task_id_1 = fail_body["task_id"]

    with get_db_session() as db:
        t1 = db.query(ProcessingTask).filter_by(task_id=failed_task_id_1).first()
        claim = db.query(Claim).filter_by(claim_id=claim_id).first()
        old_rep = db.query(Report).filter_by(id=old_rep_id).first()
        assert t1 is not None and t1.status == "FAILED"
        assert t1.error_code == "ENQUEUE_FAILED"
        assert claim.final_verdict is None
        assert old_rep.status == "SUPERSEDED"

    # 2. Simulate broker raising an exception
    with patch.object(queue_manager.threaded_broker, "enqueue", side_effect=RuntimeError("executor down")):
        fail_res_exc = client.post(f"/api/claims/{claim_id}/retry-task")
    assert fail_res_exc.status_code == 503
    failed_task_id_2 = fail_res_exc.get_json()["task_id"]
    assert failed_task_id_2 != failed_task_id_1

    with get_db_session() as db:
        t2 = db.query(ProcessingTask).filter_by(task_id=failed_task_id_2).first()
        assert t2 is not None and t2.status == "FAILED"
        assert "executor down" in (t2.error_message or "")

    # 3. Restore real broker and verify claim recovers cleanly on subsequent retry
    recover_res = client.post(f"/api/claims/{claim_id}/retry-task")
    assert recover_res.status_code == 202
    recover_task_id = recover_res.get_json()["task_id"]
    assert _wait_for_task_completion(recover_task_id) == "COMPLETED"

    with get_db_session() as db:
        claim_after = db.query(Claim).filter_by(claim_id=claim_id).first()
        active_reports = (
            db.query(Report)
            .filter_by(claim_id=claim_id, report_type="VERIFICATION_AUDIT", status="ACTIVE")
            .all()
        )
        assert claim_after.final_verdict == VERDICT_MANUAL_REVIEW
        assert len(active_reports) == 1
        assert active_reports[0].id != old_rep_id


def test_f01_race_test_e_concurrent_retries_do_not_supersede_new_report(reconciled_app, monkeypatch):
    """Test E: Two simultaneous retries share one new task and neither supersedes the newly frozen report."""
    import concurrent.futures
    import threading
    import backend.services.queue.manager as queue_mgr_mod
    from backend.database.models import ProcessingTask

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    claim_id = "CLM-20261211-RE05"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    old_rep_id = _seed_completed_claim_with_frozen_report(
        claim_id, owner_id, prior_task_id="task-prior-re05", prior_task_status="FAILED"
    )

    real_pipeline = queue_mgr_mod.execute_claim_processing_pipeline
    http_requests_done = threading.Event()
    worker_finished = threading.Event()

    def synchronized_pipeline(claim_id: str, task_id: str | None = None, worker_id: str = "worker"):
        try:
            # Wait briefly so both HTTP retry threads finish before worker commits COMPLETED,
            # exercising concurrent-active deduplication and verifying no post-dispatch invalidation occurs.
            http_requests_done.wait(timeout=10)
            return real_pipeline(claim_id=claim_id, task_id=task_id, worker_id=worker_id)
        finally:
            worker_finished.set()

    monkeypatch.setattr(queue_mgr_mod, "execute_claim_processing_pipeline", synchronized_pipeline)

    barrier = threading.Barrier(2)

    def send_retry():
        local_client = reconciled_app.test_client()
        _login(local_client, owner_id)
        barrier.wait(timeout=10)
        return local_client.post(f"/api/claims/{claim_id}/retry-task")

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(send_retry)
            f2 = pool.submit(send_retry)
            r1 = f1.result(timeout=15)
            r2 = f2.result(timeout=15)
    finally:
        http_requests_done.set()

    assert r1.status_code == 202
    assert r2.status_code == 202
    tid1 = r1.get_json()["task_id"]
    tid2 = r2.get_json()["task_id"]
    assert tid1 == tid2
    assert tid1 != "task-prior-re05"

    assert worker_finished.wait(timeout=20), "Worker thread did not finish"
    assert _wait_for_task_completion(tid1) == "COMPLETED"

    with get_db_session() as db:
        tasks = db.query(ProcessingTask).filter_by(claim_id=claim_id).all()
        claim = db.query(Claim).filter_by(claim_id=claim_id).first()
        old_rep = db.query(Report).filter_by(id=old_rep_id).first()
        active_reports = (
            db.query(Report)
            .filter_by(claim_id=claim_id, report_type="VERIFICATION_AUDIT", status="ACTIVE")
            .all()
        )
        # Only the prior FAILED task + 1 deduplicated retry task exist
        assert len(tasks) == 2
        assert claim.final_verdict == VERDICT_MANUAL_REVIEW
        assert old_rep.status == "SUPERSEDED"
        assert len(active_reports) == 1
        assert active_reports[0].id != old_rep_id
        assert Path(active_reports[0].report_path).exists()


# ---------------------------------------------------------------------------
# 8. Post-Audit Fix Pass: F-05 Freshness, Failed-Task Guard & Recovery Ordering
# ---------------------------------------------------------------------------

def test_f05_post_freeze_nlp_and_document_invalidate_snapshot_safely(reconciled_app, monkeypatch):
    """F-05: Newer NLP analysis or Document invalidates frozen PDF; unchanged & null timestamps behave safely."""
    from datetime import datetime, timedelta, timezone
    from backend.services.receipt import freeze_report

    claim_id = "CLM-20261211-F05B"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    client = reconciled_app.test_client()
    _login(client, owner_id)
    assert client.post(f"/api/claims/{claim_id}/verdict", json={"force": True}).status_code == 200

    rep = freeze_report(
        claim_id=claim_id,
        user_id=owner_id,
        report_type="VERIFICATION_AUDIT",
        upload_root=Config.UPLOAD_FOLDER,
        reports_root=Config.REPORTS_FOLDER,
    )
    assert rep is not None
    rep_id = rep["id"]

    # 1. Unchanged sources -> persisted snapshot is reused
    unchanged_res = client.get(f"/api/claims/{claim_id}/document-report")
    assert unchanged_res.status_code == 200
    assert unchanged_res.headers.get("X-Report-Source") == "persisted-snapshot"

    # 2. Missing/null decision_timestamp or unparsed created_at on evidence fails safely without crashing
    from backend.routes.claims import _to_utc_datetime
    assert _to_utc_datetime(None) is None
    assert _to_utc_datetime("") is None
    assert _to_utc_datetime("2026-12-11T12:00:00Z").tzinfo is not None

    with get_db_session() as db:
        c_row = db.query(Claim).filter_by(claim_id=claim_id).first()
        saved_decision_ts = c_row.decision_timestamp
        c_row.decision_timestamp = None
        db.commit()

    null_decision_res = client.get(f"/api/claims/{claim_id}/report")
    assert null_decision_res.status_code == 200
    assert null_decision_res.headers.get("X-Report-Source") == "persisted-snapshot"

    with get_db_session() as db:
        c_row = db.query(Claim).filter_by(claim_id=claim_id).first()
        c_row.decision_timestamp = saved_decision_ts
        db.commit()

    # 3. Newer Document created after frozen snapshot -> invalidates persisted snapshot
    with get_db_session() as db:
        rep_row = db.query(Report).filter_by(id=rep_id).first()
        future_dt = (rep_row.created_at + timedelta(seconds=15)) if rep_row.created_at else datetime.now(timezone.utc)
        db.add(
            Document(
                claim_id=claim_id,
                document_type="SURVEYOR_ADDENDUM",
                original_filename="addendum.pdf",
                stored_filename=f"{claim_id}_addendum.pdf",
                file_path=f"{claim_id}/addendum.pdf",
                file_extension=".pdf",
                file_size=1024,
                created_at=future_dt,
            )
        )
        db.commit()

    doc_stale_res = client.get(f"/api/claims/{claim_id}/document-report")
    assert doc_stale_res.status_code == 200
    assert doc_stale_res.headers.get("X-Report-Source") == "dynamic-stream"

    # Normalize future-dated test document timestamp back to past before freezing rep2
    with get_db_session() as db:
        db.query(Document).filter_by(claim_id=claim_id, document_type="SURVEYOR_ADDENDUM").update(
            {"created_at": datetime.now(timezone.utc) - timedelta(minutes=1)}
        )
        db.commit()

    # 4. Re-freeze fresh snapshot, then create newer NLP analysis -> snapshot invalidated on /report & /document-report
    rep2 = freeze_report(
        claim_id=claim_id,
        user_id=owner_id,
        report_type="VERIFICATION_AUDIT",
        upload_root=Config.UPLOAD_FOLDER,
        reports_root=Config.REPORTS_FOLDER,
    )
    assert rep2 is not None
    assert client.get(f"/api/claims/{claim_id}/report").headers.get("X-Report-Source") == "persisted-snapshot"

    with get_db_session() as db:
        rep2_row = db.query(Report).filter_by(id=rep2["id"]).first()
        nlp_future_dt = (rep2_row.created_at + timedelta(seconds=20)) if rep2_row.created_at else datetime.now(timezone.utc)
        db.add(
            ClaimNLPAnalysis(
                claim_id=claim_id,
                original_narrative="Updated bumper and fender scratch report.",
                accident_type="Collision",
                accident_type_confidence=0.9,
                processing_status="completed",
                created_at=nlp_future_dt,
                updated_at=nlp_future_dt,
            )
        )
        db.commit()

    nlp_stale_res = client.get(f"/api/claims/{claim_id}/report")
    assert nlp_stale_res.status_code == 200
    assert nlp_stale_res.headers.get("X-Report-Source") == "dynamic-stream"

    # 5. Corrupted/null Report.created_at fails safe to dynamic-stream
    monkeypatch.setattr(
        "backend.routes.claims.get_active_frozen_report",
        lambda *_a, **_k: {**rep2, "created_at": None},
    )
    null_rep_res = client.get(f"/api/claims/{claim_id}/document-report")
    assert null_rep_res.status_code == 200
    assert null_rep_res.headers.get("X-Report-Source") == "dynamic-stream"


def test_failed_task_guard_blocks_failed_and_enqueue_failed_workers(reconciled_app):
    """Failed-task guard: delayed worker cannot execute FAILED or ENQUEUE_FAILED tasks."""
    from backend.database.models import ProcessingTask

    claim_id = "CLM-20261211-GRD1"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    with get_db_session() as db:
        db.add_all([
            ProcessingTask(
                task_id="task-grd-failed",
                claim_id=claim_id,
                user_id=owner_id,
                status="FAILED",
                current_stage="VERIFICATION",
                error_code="PIPELINE_ERROR",
            ),
            ProcessingTask(
                task_id="task-grd-enqfail",
                claim_id=claim_id,
                user_id=owner_id,
                status="FAILED",
                current_stage="ENQUEUE_FAILED",
                error_code="ENQUEUE_FAILED",
            ),
            ProcessingTask(
                task_id="task-grd-enqcode-queued",
                claim_id=claim_id,
                user_id=owner_id,
                status="QUEUED",
                current_stage="INTAKE",
                error_code="ENQUEUE_FAILED",
            ),
        ])
        db.commit()

    for tid, expected_status in [
        ("task-grd-failed", "FAILED"),
        ("task-grd-enqfail", "FAILED"),
        ("task-grd-enqcode-queued", "QUEUED"),
    ]:
        with patch("backend.services.verification.ClaimVerificationService.verify_claim") as mock_verif:
            res = execute_claim_processing_pipeline(claim_id=claim_id, task_id=tid, worker_id="delayed_worker")
        assert res["success"] is False
        assert res["skipped"] is True
        mock_verif.assert_not_called()
        with get_db_session() as db:
            row = db.query(ProcessingTask).filter_by(task_id=tid).first()
            assert row.status == expected_status


def test_failed_task_guard_blocks_duplicate_worker_and_allows_valid_retry(reconciled_app, monkeypatch):
    """Atomic task claim allows exactly one worker on QUEUED task, blocks duplicate, and permits retry."""
    import concurrent.futures
    import threading
    from backend.database.models import ProcessingTask
    from backend.services.verification import ClaimVerificationService

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    claim_id = "CLM-20261211-GRD2"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    with get_db_session() as db:
        db.add(
            ProcessingTask(
                task_id="task-grd-dup-q",
                claim_id=claim_id,
                user_id=owner_id,
                status="QUEUED",
                current_stage="INTAKE",
            )
        )
        db.commit()

    orig_verify = ClaimVerificationService.verify_claim
    in_pipeline = threading.Event()
    release_pipeline = threading.Event()

    def slow_verify(claim_id: str, force: bool = False):
        in_pipeline.set()
        assert release_pipeline.wait(timeout=15)
        return orig_verify(claim_id=claim_id, force=force)

    with patch.object(ClaimVerificationService, "verify_claim", side_effect=slow_verify):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(execute_claim_processing_pipeline, claim_id, "task-grd-dup-q", "worker-1")
            assert in_pipeline.wait(timeout=10), "Primary worker did not enter verify stage"
            # Second worker receives duplicate delivery of same task while primary is still PROCESSING
            f2 = pool.submit(execute_claim_processing_pipeline, claim_id, "task-grd-dup-q", "worker-2")
            r2 = f2.result(timeout=10)
            assert r2["success"] is False
            assert r2["skipped"] is True
            release_pipeline.set()
            r1 = f1.result(timeout=15)
            assert r1["success"] is True

    # Simulate failure followed by legitimate /retry-task transition to new QUEUED task
    with get_db_session() as db:
        t = db.query(ProcessingTask).filter_by(task_id="task-grd-dup-q").first()
        t.status = "FAILED"
        db.commit()

    client = reconciled_app.test_client()
    _login(client, owner_id)
    retry_res = client.post(f"/api/claims/{claim_id}/retry-task")
    assert retry_res.status_code == 202
    new_tid = retry_res.get_json()["task_id"]
    assert new_tid != "task-grd-dup-q"
    assert _wait_for_task_completion(new_tid) == "COMPLETED"


def test_failed_task_guard_blocks_delayed_worker_after_redis_timeout_enqueue_fail(reconciled_app, monkeypatch):
    """Ambiguous Redis timeout marks task ENQUEUE_FAILED; delayed Redis worker cannot execute it."""
    from backend.database.models import ProcessingTask
    from backend.services.queue.manager import queue_manager

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "redis")
    claim_id = "CLM-20261211-GRD3"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    class _TimeoutRedis:
        def is_healthy(self):
            return True

        def enqueue(self, task_id: str, claim_id: str) -> bool:
            raise TimeoutError("Redis socket read timed out after push")

    monkeypatch.setattr(queue_manager, "redis_broker", _TimeoutRedis())
    client = reconciled_app.test_client()
    _login(client, owner_id)

    with patch.object(queue_manager.threaded_broker, "enqueue", return_value=False):
        res = client.post(f"/api/claims/{claim_id}/retry-task")
    assert res.status_code == 503
    ambiguous_tid = res.get_json()["task_id"]

    # Delayed worker pops payload from Redis later and attempts execution
    with patch("backend.services.verification.ClaimVerificationService.verify_claim") as mock_verif:
        delayed_res = execute_claim_processing_pipeline(claim_id=claim_id, task_id=ambiguous_tid, worker_id="redis-delayed")
    assert delayed_res["success"] is False
    assert delayed_res["skipped"] is True
    mock_verif.assert_not_called()
    with get_db_session() as db:
        t = db.query(ProcessingTask).filter_by(task_id=ambiguous_tid).first()
        assert t.status == "FAILED"
        assert t.error_code == "ENQUEUE_FAILED"


def test_recovery_commits_before_dispatch_and_respects_terminal_and_failure_states(reconciled_app, monkeypatch):
    """Recovery ordering: commits QUEUED before dispatch, skips terminal tasks, handles commit/broker failures."""
    from datetime import datetime, timedelta, timezone
    import threading
    import backend.services.queue.manager as queue_mgr_mod
    from backend.database.models import ProcessingTask
    from backend.services.queue.manager import queue_manager

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    claim_id = "CLM-20261211-RCV1"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    stale_ts = datetime.now(timezone.utc) - timedelta(minutes=15)
    with get_db_session() as db:
        db.add_all([
            ProcessingTask(
                task_id="task-rcv-stale",
                claim_id=claim_id,
                user_id=owner_id,
                status="PROCESSING",
                current_stage="OCR_PROCESSING",
                retry_count=0,
                max_retries=2,
                created_at=stale_ts,
                updated_at=stale_ts,
            ),
            ProcessingTask(
                task_id="task-rcv-done",
                claim_id=claim_id,
                user_id=owner_id,
                status="COMPLETED",
                current_stage="COMPLETED",
                retry_count=0,
                max_retries=2,
                created_at=stale_ts,
                updated_at=stale_ts,
            ),
            ProcessingTask(
                task_id="task-rcv-failed",
                claim_id=claim_id,
                user_id=owner_id,
                status="FAILED",
                current_stage="FAILED",
                retry_count=0,
                max_retries=2,
                created_at=stale_ts,
                updated_at=stale_ts,
            ),
        ])
        db.commit()

    # 1. Verify worker observes committed QUEUED state on entry and finishes cleanly
    real_pipeline = queue_mgr_mod.execute_claim_processing_pipeline
    observed_pre_claim = {}
    worker_finished = threading.Event()

    def inspect_before_claim(claim_id: str, task_id: str | None = None, worker_id: str = "worker"):
        try:
            with get_db_session() as db:
                row = db.query(ProcessingTask).filter_by(task_id=task_id).first()
                observed_pre_claim["status"] = row.status if row else None
                observed_pre_claim["retry_count"] = row.retry_count if row else None
            return real_pipeline(claim_id=claim_id, task_id=task_id, worker_id=worker_id)
        finally:
            worker_finished.set()

    monkeypatch.setattr(queue_mgr_mod, "execute_claim_processing_pipeline", inspect_before_claim)
    recovered_count = queue_manager.recover_stale_tasks(timeout_seconds=60)
    assert recovered_count == 1
    # Consecutive recovery call must not dispatch again
    assert queue_manager.recover_stale_tasks(timeout_seconds=60) == 0

    assert worker_finished.wait(timeout=20)
    assert observed_pre_claim["status"] == "QUEUED"
    assert observed_pre_claim["retry_count"] == 1
    assert _wait_for_task_completion("task-rcv-stale") == "COMPLETED"

    with get_db_session() as db:
        assert db.query(ProcessingTask).filter_by(task_id="task-rcv-done").first().status == "COMPLETED"
        assert db.query(ProcessingTask).filter_by(task_id="task-rcv-failed").first().status == "FAILED"

    # 2. Verify broker dispatch failure during recovery marks task FAILED/ENQUEUE_FAILED
    with get_db_session() as db:
        db.add(
            ProcessingTask(
                task_id="task-rcv-broker-fail",
                claim_id=claim_id,
                user_id=owner_id,
                status="PROCESSING",
                current_stage="DAMAGE_ANALYSIS",
                retry_count=0,
                max_retries=2,
                created_at=stale_ts,
                updated_at=stale_ts,
            )
        )
        db.commit()

    with patch.object(queue_manager.threaded_broker, "enqueue", return_value=False):
        assert queue_manager.recover_stale_tasks(timeout_seconds=60) == 1
    with get_db_session() as db:
        bf_row = db.query(ProcessingTask).filter_by(task_id="task-rcv-broker-fail").first()
        assert bf_row.status == "FAILED"
        assert bf_row.error_code == "ENQUEUE_FAILED"


def test_recovery_db_commit_failure_prevents_dispatch(reconciled_app, monkeypatch):
    """Recovery ordering: DB commit failure aborts recovery and never dispatches uncommitted tasks."""
    from datetime import datetime, timedelta, timezone
    from backend.database.models import ProcessingTask
    from backend.services.queue.manager import queue_manager

    monkeypatch.setattr(Config, "QUEUE_BROKER_TYPE", "threaded")
    claim_id = "CLM-20261211-RCV2"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id)

    stale_ts = datetime.now(timezone.utc) - timedelta(minutes=15)
    with get_db_session() as db:
        db.add(
            ProcessingTask(
                task_id="task-rcv-commit-fail",
                claim_id=claim_id,
                user_id=owner_id,
                status="PROCESSING",
                current_stage="INTAKE",
                retry_count=0,
                max_retries=2,
                created_at=stale_ts,
                updated_at=stale_ts,
            )
        )
        db.commit()

    from contextlib import contextmanager
    import backend.services.queue.manager as queue_mgr_mod
    from backend.database.db import get_db_session as orig_get_db_session

    @contextmanager
    def failing_commit_session():
        with orig_get_db_session() as real_db:
            orig_commit = real_db.commit
            def _boom():
                raise RuntimeError("simulated DB commit failure")
            real_db.commit = _boom
            try:
                yield real_db
            finally:
                real_db.commit = orig_commit

    monkeypatch.setattr(queue_mgr_mod, "get_db_session", failing_commit_session)
    with patch.object(queue_manager, "_dispatch_task") as mock_dispatch:
        with pytest.raises(RuntimeError, match="simulated DB commit failure"):
            queue_manager.recover_stale_tasks(timeout_seconds=60)
        mock_dispatch.assert_not_called()

    monkeypatch.setattr(queue_mgr_mod, "get_db_session", orig_get_db_session)
    with get_db_session() as db:
        row = db.query(ProcessingTask).filter_by(task_id="task-rcv-commit-fail").first()
        assert row.status == "PROCESSING"
        assert row.retry_count == 0


# ---------------------------------------------------------------------------
# 9. AUD-01 & AUD-02 Runtime Enforcement Regression Tests
# ---------------------------------------------------------------------------

def test_aud01_serve_production_defaults_and_linux_auto_single_worker(monkeypatch):
    """AUD-01: serve_production defaults to 1 worker, Linux auto runs Gunicorn --workers 1, Dockerfile & README match."""
    import inspect as py_inspect
    import subprocess as py_subproc
    import scripts.serve_production as serve_prod

    sig = py_inspect.signature(serve_prod.run_server)
    assert sig.parameters["workers"].default == 1

    captured = {}

    def fake_run(cmd, check=False):
        captured["cmd"] = list(cmd)
        captured["check"] = check
        return None

    monkeypatch.setattr(serve_prod.platform, "system", lambda: "Linux")
    monkeypatch.setattr(serve_prod.platform, "platform", lambda: "Linux-x86_64")
    monkeypatch.setattr(py_subproc, "run", fake_run)

    serve_prod.run_server(host="127.0.0.1", port=5001, threads=8, server_type="auto")
    cmd = captured["cmd"]
    assert "gunicorn" in cmd
    w_idx = cmd.index("--workers")
    assert cmd[w_idx + 1] == "1"

    repo_root = Path(__file__).resolve().parent.parent
    df_text = (repo_root / "Dockerfile").read_text(encoding="utf-8")
    assert '"--workers", "1"' in df_text
    readme_text = (repo_root / "README.md").read_text(encoding="utf-8")
    assert "--workers 1" in readme_text


def test_aud01_serve_production_windows_waitress_unchanged(monkeypatch):
    """AUD-01: Windows Waitress mode remains unchanged and invokes waitress.serve with single process."""
    import sys
    import types
    import scripts.serve_production as serve_prod

    served = {}
    fake_waitress = types.ModuleType("waitress")
    fake_waitress.__version__ = "test"

    def fake_serve(app_obj, host=None, port=None, threads=None):
        served["app"] = app_obj
        served["host"] = host
        served["port"] = port
        served["threads"] = threads

    fake_waitress.serve = fake_serve
    fake_app_sentinel = object()
    fake_wsgi = types.ModuleType("wsgi")
    fake_wsgi.app = fake_app_sentinel

    monkeypatch.setattr(serve_prod.platform, "system", lambda: "Windows")
    monkeypatch.setitem(sys.modules, "waitress", fake_waitress)
    monkeypatch.setitem(sys.modules, "wsgi", fake_wsgi)

    serve_prod.run_server(host="127.0.0.1", port=5001, threads=6, server_type="auto")
    assert served == {"app": fake_app_sentinel, "host": "127.0.0.1", "port": 5001, "threads": 6}


def test_aud01_serve_production_rejects_unsupported_multi_worker(monkeypatch):
    """AUD-01: Explicit --workers > 1 or < 1 is rejected clearly rather than silently ignored."""
    import sys
    import scripts.serve_production as serve_prod

    with pytest.raises(ValueError, match="single application process"):
        serve_prod.run_server(host="127.0.0.1", port=5001, threads=8, workers=4, server_type="gunicorn")

    with pytest.raises(ValueError, match="single application process"):
        serve_prod.run_server(host="127.0.0.1", port=5001, threads=8, workers=0, server_type="waitress")

    monkeypatch.setattr(sys, "argv", ["serve_production.py", "--workers", "4"])
    with pytest.raises(SystemExit) as exc_info:
        serve_prod.main()
    assert exc_info.value.code == 2


def test_aud02_redis_mode_empty_blpop_and_connection_error_never_poll_sqlite(reconciled_app, monkeypatch):
    """AUD-02: --broker redis never queries SQLite on empty blpop() or Redis connection failures."""
    from backend.database.models import ProcessingTask
    from backend.services.queue.manager import queue_manager
    import scripts.run_worker as run_worker_mod

    claim_id = "CLM-20261211-A201"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id)

    with get_db_session() as db:
        db.add(
            ProcessingTask(
                task_id="task-aud02-q1",
                claim_id=claim_id,
                user_id=owner_id,
                status="QUEUED",
                current_stage="INTAKE",
            )
        )
        db.commit()

    class _EmptyRedisClient:
        def __init__(self):
            self.blpop_calls = 0

        def blpop(self, key, timeout=1):
            self.blpop_calls += 1
            return None

    class _HealthyEmptyRedisBroker:
        def __init__(self):
            self._client = _EmptyRedisClient()

        def is_healthy(self):
            return True

    empty_broker = _HealthyEmptyRedisBroker()
    monkeypatch.setattr(queue_manager, "redis_broker", empty_broker)
    monkeypatch.setattr(queue_manager, "recover_stale_tasks", lambda timeout_seconds=300: 0)

    # 1. Empty blpop -> returns cleanly without executing SQLite QUEUED task
    with patch("scripts.run_worker.execute_claim_processing_pipeline") as mock_pipe:
        run_worker_mod.run_worker_loop(broker_type="redis", poll_interval=0.05, single_run=True)
    assert empty_broker._client.blpop_calls == 1
    mock_pipe.assert_not_called()

    # 2. Redis connection failure (unhealthy and blpop raising ConnectionError) -> never falls through to SQLite
    class _UnhealthyRedisBroker:
        def is_healthy(self):
            return False

    monkeypatch.setattr(queue_manager, "redis_broker", _UnhealthyRedisBroker())
    with patch("scripts.run_worker.execute_claim_processing_pipeline") as mock_pipe:
        run_worker_mod.run_worker_loop(broker_type="redis", poll_interval=0.01, single_run=True)
    mock_pipe.assert_not_called()

    class _ErrorRedisClient:
        def blpop(self, key, timeout=1):
            raise ConnectionError("redis connection dropped")

    class _ErrorRedisBroker:
        def __init__(self):
            self._client = _ErrorRedisClient()

        def is_healthy(self):
            return True

    err_broker = _ErrorRedisBroker()
    monkeypatch.setattr(queue_manager, "redis_broker", err_broker)
    with patch("scripts.run_worker.execute_claim_processing_pipeline") as mock_pipe:
        run_worker_mod.run_worker_loop(broker_type="redis", poll_interval=0.01, single_run=True)
    mock_pipe.assert_not_called()
    assert err_broker._client is None

    with get_db_session() as db:
        assert db.query(ProcessingTask).filter_by(task_id="task-aud02-q1").first().status == "QUEUED"


def test_aud02_redis_mode_processes_valid_payload_and_guard_blocks_duplicates(reconciled_app, monkeypatch):
    """AUD-02: --broker redis executes valid payload and atomic guard blocks duplicate delivery."""
    from backend.database.models import ProcessingTask
    from backend.services.queue.manager import queue_manager
    import scripts.run_worker as run_worker_mod

    claim_id = "CLM-20261211-A202"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    task_id = "task-aud02-valid"
    with get_db_session() as db:
        db.add(
            ProcessingTask(
                task_id=task_id,
                claim_id=claim_id,
                user_id=owner_id,
                status="QUEUED",
                current_stage="INTAKE",
            )
        )
        db.commit()

    payload_bytes = json.dumps({"task_id": task_id, "claim_id": claim_id}).encode("utf-8")

    class _PayloadRedisClient:
        def blpop(self, key, timeout=1):
            return (b"claimsense:tasks:claims", payload_bytes)

    class _PayloadRedisBroker:
        def __init__(self):
            self._client = _PayloadRedisClient()

        def is_healthy(self):
            return True

    monkeypatch.setattr(queue_manager, "redis_broker", _PayloadRedisBroker())
    monkeypatch.setattr(queue_manager, "recover_stale_tasks", lambda timeout_seconds=300: 0)

    # First delivery processes cleanly
    run_worker_mod.run_worker_loop(broker_type="redis", poll_interval=0.05, single_run=True)
    with get_db_session() as db:
        t = db.query(ProcessingTask).filter_by(task_id=task_id).first()
        assert t.status == "COMPLETED"
        assert db.query(ClaimVerificationRun).filter_by(claim_id=claim_id).count() == 1

    # Duplicate Redis delivery is rejected cleanly by atomic _claim_task_for_execution guard
    run_worker_mod.run_worker_loop(broker_type="redis", poll_interval=0.05, single_run=True)
    with get_db_session() as db:
        assert db.query(ClaimVerificationRun).filter_by(claim_id=claim_id).count() == 1


def test_aud02_explicit_sqlite_polling_mode_processes_queued_task(reconciled_app, monkeypatch):
    """AUD-02: Explicit SQLite polling mode (--broker sqlite/threaded) selects and completes QUEUED tasks."""
    from backend.database.models import ProcessingTask
    from backend.services.queue.manager import queue_manager
    import scripts.run_worker as run_worker_mod

    claim_id = "CLM-20261211-A203"
    owner_id = reconciled_app.config["REC_OWNER_ID"]
    _seed_discrepancy_claim(claim_id, owner_id, with_vehicle_photo_file=True, upload_dir=Config.UPLOAD_FOLDER)

    task_id = "task-aud02-sqlite"
    with get_db_session() as db:
        db.add(
            ProcessingTask(
                task_id=task_id,
                claim_id=claim_id,
                user_id=owner_id,
                status="QUEUED",
                current_stage="INTAKE",
            )
        )
        db.commit()

    class _SpyRedisBroker:
        def __init__(self):
            self.health_checked = False

        def is_healthy(self):
            self.health_checked = True
            return True

    spy_redis = _SpyRedisBroker()
    monkeypatch.setattr(queue_manager, "redis_broker", spy_redis)
    monkeypatch.setattr(queue_manager, "recover_stale_tasks", lambda timeout_seconds=300: 0)

    run_worker_mod.run_worker_loop(broker_type="sqlite", poll_interval=0.05, single_run=True)
    assert spy_redis.health_checked is False

    with get_db_session() as db:
        t = db.query(ProcessingTask).filter_by(task_id=task_id).first()
        c = db.query(Claim).filter_by(claim_id=claim_id).first()
        assert t.status == "COMPLETED"
        assert c.final_verdict == VERDICT_MANUAL_REVIEW



