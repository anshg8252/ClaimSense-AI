"""Phase 4 Verification: Controlled ClaimSense AI Integration Visual & Performance Tests.

Tests the integrated ClaimSense AI backend with models/cardd4000/yolov8n_best.pt
against the legacy models/phase5/best.pt across all 6 CarDD damage classes:
  - API status & schema compatibility (/api/vision/status, /api/claims, /analyze-damage)
  - Before/after detections, bounding boxes, labels, confidence scores
  - CPU & CUDA GPU inference latency and GPU VRAM usage
  - Annotated output saving under runs/cardd4000/integration_verification/
"""

from __future__ import annotations

import hashlib
import io
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

WORKTREE_ROOT = Path(__file__).resolve().parent.parent
if str(WORKTREE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKTREE_ROOT))

import torch

from backend.app import create_app
from backend.config import Config
from backend.database.db import close_engine, get_db_session
from backend.database.models import User
from backend.services.vision import VehicleDamageDetector, CARDD_CLASS_NAMES
from backend.services.vision.visualization import create_annotated_image

OUT_DIR = WORKTREE_ROOT / "runs" / "cardd4000" / "integration_verification"
TEST_IMAGES_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\images")
TEST_LABELS_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\test\labels")

OLD_PT = WORKTREE_ROOT / "models" / "phase5" / "best.pt"
NEW_PT = WORKTREE_ROOT / "models" / "cardd4000" / "yolov8n_best.pt"
DESKTOP_PROD_PT = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def pick_one_image_per_class() -> list[dict]:
    """Selects 6 representative CarDD test images—one per damage category."""
    preferred = {
        "tire flat": "000012.jpg",
        "glass shatter": "000090.jpg",
        "lamp broken": "000040.jpg",
        "crack": "000044.jpg",
        "dent": "000033.jpg",
        "scratch": "000015.jpg",
    }
    selected = []
    for cid, cname in CARDD_CLASS_NAMES.items():
        fname = preferred[cname]
        img_path = TEST_IMAGES_DIR / fname
        lbl_path = TEST_LABELS_DIR / f"{img_path.stem}.txt"
        gt_ids = sorted({int(ln.split()[0]) for ln in lbl_path.read_text(encoding="utf-8").splitlines() if ln.strip()})
        selected.append(
            {
                "target_class": cname,
                "filename": fname,
                "path": img_path,
                "gt_classes": [CARDD_CLASS_NAMES[g] for g in gt_ids],
            }
        )
    return selected


def run_api_e2e_check() -> dict:
    """Runs Flask API compatibility & end-to-end damage endpoint checks via test_client."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
        tmp = Path(tmpdir)
        uploads = tmp / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)

        class VerifyCfg(Config):
            TESTING = True
            UPLOAD_FOLDER = uploads
            REPORTS_FOLDER = tmp / "reports"
            DATA_FOLDER = tmp / "data"
            DATABASE_PATH = tmp / "verify_phase4.db"
            SQLALCHEMY_DATABASE_URI = f"sqlite:///{(tmp / 'verify_phase4.db').as_posix()}"

        app = create_app(VerifyCfg)
        client = app.test_client()

        with get_db_session() as db:
            u = User(
                username="phase4_verifier",
                email="phase4@claimsense.test",
                full_name="Phase 4 Verifier",
                role="user",
            )
            u.set_password("VerifyPass123!")
            db.add(u)
            db.flush()

        login_res = client.post(
            "/api/auth/login",
            json={"identifier": "phase4_verifier", "password": "VerifyPass123!"},
        )
        assert login_res.status_code == 200

        status_res = client.get("/api/vision/status")
        status_json = status_res.get_json()

        # Submit claim with a clear CarDD test image (000042.jpg: glass shatter + dent + etc.)
        sample_img = TEST_IMAGES_DIR / "000042.jpg"
        payload = {
            "claimant_name": "Phase4 Integration Tester",
            "policy_number": "POL-CARDD4000-01",
            "vehicle_number": "MH-01-CD-4000",
            "accident_date": "2026-12-01",
            "claim_description": "Windshield shattered and front hood dented in collision.",
            "policy_document": (io.BytesIO(b"%PDF-1.4 dummy policy"), "policy.pdf"),
            "claim_form": (io.BytesIO(b"%PDF-1.4 dummy form"), "form.pdf"),
            "invoice_document": (io.BytesIO(b"%PDF-1.4 dummy invoice"), "invoice.pdf"),
            "vehicle_image": (io.BytesIO(sample_img.read_bytes()), sample_img.name),
        }
        create_res = client.post("/api/claims", data=payload, content_type="multipart/form-data")
        assert create_res.status_code == 201, create_res.get_data(as_text=True)
        cid = create_res.get_json()["claim_id"]

        dmg_res = client.post(f"/api/claims/{cid}/analyze-damage", json={"conf_threshold": 0.15})
        assert dmg_res.status_code == 200
        dmg_json = dmg_res.get_json()

        get_dmg = client.get(f"/api/claims/{cid}/damage-analysis")
        assert get_dmg.status_code == 200
        get_dmg_json = get_dmg.get_json()

        ann_res = client.get(f"/api/claims/{cid}/annotated-image")
        assert ann_res.status_code == 200
        annotated_bytes = len(ann_res.data)
        ann_res.close()

        close_engine()

        return {
            "vision_status_http": status_res.status_code,
            "vision_status_payload": {
                "success": status_json.get("success"),
                "status": status_json.get("status"),
                "model_available": status_json.get("model_available"),
                "model_name": status_json.get("model_name"),
                "model_version": status_json.get("model_version"),
                "detection_method": status_json.get("detection_method"),
                "model_path": status_json.get("model_path"),
                "device": status_json.get("device"),
                "classes": status_json.get("classes"),
            },
            "claim_submission_http": create_res.status_code,
            "analyze_damage_http": dmg_res.status_code,
            "analyze_damage_summary": {
                "total_detections": dmg_json["analysis"]["total_detections"],
                "damage_categories": dmg_json["analysis"]["damage_categories"],
                "highest_confidence": dmg_json["analysis"]["highest_confidence"],
                "processing_time_ms": dmg_json["analysis"]["processing_time_ms"],
                "detections": dmg_json["analysis"]["detections"],
            },
            "get_damage_analysis_analyzed": get_dmg_json.get("analyzed"),
            "annotated_image_bytes": annotated_bytes,
        }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    before_dir = OUT_DIR / "before_phase5"
    after_dir = OUT_DIR / "after_cardd4000"
    before_dir.mkdir(parents=True, exist_ok=True)
    after_dir.mkdir(parents=True, exist_ok=True)

    # 1. API E2E check
    api_result = run_api_e2e_check()

    # 2. Before/after comparison on 6 representative images (1 per CarDD class) using backend conf=0.15, iou=0.45
    old_detector = VehicleDamageDetector(model_path=OLD_PT, device="cpu")
    new_detector_cpu = VehicleDamageDetector(model_path=NEW_PT, device="cpu")
    new_detector_gpu = VehicleDamageDetector(model_path=NEW_PT, device="0")

    samples = pick_one_image_per_class()
    # Warmup GPU detector
    new_detector_gpu.detect_damage(samples[0]["path"], conf_threshold=0.15, iou_threshold=0.45)
    if torch.cuda.is_available():
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats(0)

    comparisons = []
    cpu_times_new = []
    gpu_times_new = []
    cpu_times_old = []

    for item in samples:
        p = item["path"]
        old_res = old_detector.detect_damage(p, conf_threshold=0.15, iou_threshold=0.45)
        new_cpu_res = new_detector_cpu.detect_damage(p, conf_threshold=0.15, iou_threshold=0.45)

        if torch.cuda.is_available():
            torch.cuda.synchronize()
        new_gpu_res = new_detector_gpu.detect_damage(p, conf_threshold=0.15, iou_threshold=0.45)
        if torch.cuda.is_available():
            torch.cuda.synchronize()

        cpu_times_old.append(old_res["processing_time_ms"])
        cpu_times_new.append(new_cpu_res["processing_time_ms"])
        gpu_times_new.append(new_gpu_res["processing_time_ms"])

        create_annotated_image(p, old_res["detections"], output_path=before_dir / item["filename"])
        create_annotated_image(p, new_cpu_res["detections"], output_path=after_dir / item["filename"])

        comparisons.append(
            {
                "target_class": item["target_class"],
                "filename": item["filename"],
                "gt_classes": item["gt_classes"],
                "before_phase5": {
                    "total_detections": old_res["total_detections"],
                    "damage_categories": old_res["damage_categories"],
                    "highest_confidence": old_res["highest_confidence"],
                    "processing_time_ms": old_res["processing_time_ms"],
                    "top3_detections": old_res["detections"][:3],
                },
                "after_cardd4000_cpu": {
                    "total_detections": new_cpu_res["total_detections"],
                    "damage_categories": new_cpu_res["damage_categories"],
                    "highest_confidence": new_cpu_res["highest_confidence"],
                    "processing_time_ms": new_cpu_res["processing_time_ms"],
                    "detections": new_cpu_res["detections"],
                },
                "after_cardd4000_gpu": {
                    "total_detections": new_gpu_res["total_detections"],
                    "damage_categories": new_gpu_res["damage_categories"],
                    "highest_confidence": new_gpu_res["highest_confidence"],
                    "processing_time_ms": new_gpu_res["processing_time_ms"],
                },
            }
        )

    gpu_peak_alloc_mib = (
        round(torch.cuda.max_memory_allocated(0) / (1024 ** 2), 2) if torch.cuda.is_available() else None
    )
    gpu_peak_res_mib = (
        round(torch.cuda.max_memory_reserved(0) / (1024 ** 2), 2) if torch.cuda.is_available() else None
    )

    # Also test a multi-damage image across all 6 categories coverage (000042.jpg + 000088.jpg)
    report = {
        "api_integration_check": api_result,
        "performance_summary_6_samples": {
            "before_phase5_cpu_mean_ms": round(statistics.mean(cpu_times_old), 2),
            "after_cardd4000_cpu_mean_ms": round(statistics.mean(cpu_times_new), 2),
            "after_cardd4000_gpu_mean_ms": round(statistics.mean(gpu_times_new), 2),
            "gpu_peak_vram_allocated_mib": gpu_peak_alloc_mib,
            "gpu_peak_vram_reserved_mib": gpu_peak_res_mib,
        },
        "before_after_examples": comparisons,
        "checkpoint_integrity": {
            "desktop_phase5_sha256": sha256_file(DESKTOP_PROD_PT),
            "worktree_phase5_sha256": sha256_file(OLD_PT),
            "worktree_cardd4000_sha256": sha256_file(NEW_PT),
            "phase5_preserved_untouched": sha256_file(DESKTOP_PROD_PT) == sha256_file(OLD_PT),
        },
    }

    out_path = OUT_DIR / "phase4_verification_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved Phase 4 verification report to {out_path}")
    print("API vision status:", json.dumps(api_result["vision_status_payload"], indent=2))
    print("Perf summary:", json.dumps(report["performance_summary_6_samples"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
