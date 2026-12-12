"""ClaimSense AI - Controlled Integration & Performance Audit for EXP-04 (YOLOv8s).

Verifies:
  1. Checkpoint SHA-256 integrity (EXP-04 copied vs source, YOLOv8n baseline, Phase 5 prod).
  2. Flask API workflow compatibility under both CPU default and CUDA (`DAMAGE_MODEL_DEVICE=0`),
     including vision status, health, claim submission, policy lookup, damage detection,
     annotated image, NLP + cross-source verification (verdict), PDF reports, and error handling.
  3. Phase 4 performance & prediction audit on 30 representative CarDD_4000/val images
     (5 per damage class; untouched test split is NOT accessed):
       - CPU vs CUDA latency (mean, median, P95) & GPU peak VRAM
       - Detection counts, confidence distribution, and class-wise behavior
       - Side-by-side comparison vs existing isolated YOLOv8n baseline (`models/cardd4000/yolov8n_best.pt`)
       - Representative annotated prediction JPEGs saved under `reports/exp04_integration/sample_predictions/`
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import statistics
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

WORKTREE_ROOT = Path(__file__).resolve().parent.parent
if str(WORKTREE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKTREE_ROOT))

import torch

from backend.app import create_app
from backend.config import Config
from backend.database.db import close_engine, get_db_session
from backend.database.models import User
from backend.services.vision import CARDD_CLASS_NAMES, VehicleDamageDetector
from backend.services.vision.visualization import create_annotated_image

OUT_DIR = WORKTREE_ROOT / "reports" / "exp04_integration"
SAMPLE_OUT_DIR = OUT_DIR / "sample_predictions"

EXP04_PT = WORKTREE_ROOT / "models" / "cardd4000" / "yolov8s_best.pt"
BASELINE_N_PT = WORKTREE_ROOT / "models" / "cardd4000" / "yolov8n_best.pt"
PHASE5_PT = WORKTREE_ROOT / "models" / "phase5" / "best.pt"
PROD_PHASE5_PT = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\models\phase5\best.pt")

VAL_IMAGES_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\val\images")
VAL_LABELS_DIR = Path(r"C:\Users\ansh9\Desktop\Claimsense Ai\datasets\CarDD_4000\val\labels")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def select_representative_val_images(per_class: int = 5) -> list[dict]:
    """Select 30 unique CarDD_4000/val images (5 per damage category) without accessing test split."""
    selected: list[dict] = []
    used_files: set[str] = set()
    by_class: dict[int, list[tuple[Path, list[int]]]] = defaultdict(list)

    for lbl_path in sorted(VAL_LABELS_DIR.glob("*.txt")):
        lines = [ln.strip() for ln in lbl_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            continue
        cids = sorted({int(ln.split()[0]) for ln in lines})
        img_path = VAL_IMAGES_DIR / f"{lbl_path.stem}.jpg"
        if img_path.exists():
            for cid in cids:
                by_class[cid].append((img_path, cids))

    # Prioritize minority/purest images first so each class has clean coverage
    for cid in [5, 3, 4, 2, 0, 1]:
        candidates = sorted(by_class[cid], key=lambda item: (len(item[1]), item[0].name))
        picked = 0
        for img_path, cids in candidates:
            if img_path.name in used_files:
                continue
            used_files.add(img_path.name)
            selected.append(
                {
                    "primary_class_id": cid,
                    "primary_class": CARDD_CLASS_NAMES[cid],
                    "filename": img_path.name,
                    "path": img_path,
                    "gt_classes": [CARDD_CLASS_NAMES[c] for c in cids],
                }
            )
            picked += 1
            if picked >= per_class:
                break

    return sorted(selected, key=lambda x: (x["primary_class_id"], x["filename"]))


def run_api_workflow_check(device_mode: str, sample_img: Path) -> dict:
    """Exercise Flask API end-to-end under configured device mode without altering singleton leaks."""
    VehicleDamageDetector._instance = None
    prev_env_dev = os.environ.get("DAMAGE_MODEL_DEVICE")
    os.environ["DAMAGE_MODEL_DEVICE"] = device_mode

    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmpdir:
            tmp = Path(tmpdir)
            uploads = tmp / "uploads"
            uploads.mkdir(parents=True, exist_ok=True)

            class AuditCfg(Config):
                TESTING = True
                DAMAGE_MODEL_DEVICE = device_mode
                UPLOAD_FOLDER = uploads
                REPORTS_FOLDER = tmp / "reports"
                DATA_FOLDER = tmp / "data"
                DATABASE_PATH = tmp / "exp04_audit.db"
                SQLALCHEMY_DATABASE_URI = f"sqlite:///{(tmp / 'exp04_audit.db').as_posix()}"

            app = create_app(AuditCfg)
            client = app.test_client()

            with get_db_session() as db:
                u = User(
                    username="exp04_auditor",
                    email="exp04@claimsense.test",
                    full_name="EXP04 Auditor",
                    role="user",
                )
                u.set_password("AuditPass123!")
                db.add(u)
                db.flush()

            login_res = client.post(
                "/api/auth/login",
                json={"identifier": "exp04_auditor", "password": "AuditPass123!"},
            )
            assert login_res.status_code == 200

            health_res = client.get("/api/health")
            ready_res = client.get("/api/health/ready")
            status_res = client.get("/api/vision/status")
            status_json = status_res.get_json()

            policy_num = "POL-EXP04-2026"
            claim_payload = {
                "claimant_name": "EXP04 Integration Tester",
                "policy_number": policy_num,
                "vehicle_number": "MH-04-EX-2026",
                "accident_date": "2026-12-05",
                "claim_description": "Vehicle sustained front lamp broken and bumper dent/scratch during parking impact.",
                "policy_document": (io.BytesIO(b"%PDF-1.4\nPolicy Number: POL-EXP04-2026\n%%EOF"), "policy.pdf"),
                "claim_form": (io.BytesIO(b"%PDF-1.4\nClaim Form for POL-EXP04-2026\n%%EOF"), "claim.pdf"),
                "invoice_document": (io.BytesIO(b"%PDF-1.4\nRepair Estimate Total Rs 18500\n%%EOF"), "invoice.pdf"),
                "vehicle_image": (io.BytesIO(sample_img.read_bytes()), sample_img.name),
            }
            submit_res = client.post("/api/claims", data=claim_payload, content_type="multipart/form-data")
            assert submit_res.status_code == 201, submit_res.get_data(as_text=True)
            cid = submit_res.get_json()["claim_id"]

            lookup_res = client.get(f"/api/claims/policy/{policy_num}")
            evidence_res = client.get(f"/api/claims/{cid}/evidence/image")
            evidence_len = len(evidence_res.data)
            evidence_res.close()
            extracted_res = client.get(f"/api/claims/{cid}/extracted")
            extracted_json = extracted_res.get_json() or {}
            dmg_res = client.post(f"/api/claims/{cid}/analyze-damage", json={"conf_threshold": 0.15, "force": True})
            nlp_res = client.post(f"/api/claims/{cid}/analyze-nlp")
            ver_res = client.post(f"/api/claims/{cid}/verify-cross-source")
            ver_summary_res = client.get(f"/api/claims/{cid}/verification/summary")
            verdict_res = client.get(f"/api/claims/{cid}/verdict")
            ann_res = client.get(f"/api/claims/{cid}/annotated-image")
            ann_len = len(ann_res.data)
            ann_res.close()
            receipt_res = client.get(f"/api/claims/{cid}/receipt")
            receipt_bytes = receipt_res.data
            receipt_len = len(receipt_bytes)
            receipt_magic = receipt_bytes[:4].decode("latin-1")
            receipt_res.close()
            pdf_res = client.get(f"/api/claims/{cid}/report")
            pdf_bytes = pdf_res.data
            pdf_len = len(pdf_bytes)
            pdf_magic = pdf_bytes[:4].decode("latin-1")
            pdf_res.close()

            import fitz
            with fitz.open(stream=pdf_bytes, filetype="pdf") as pdf_doc:
                pdf_text = " ".join(page.get_text() for page in pdf_doc)
            with fitz.open(stream=receipt_bytes, filetype="pdf") as rec_doc:
                receipt_text = " ".join(page.get_text() for page in rec_doc)
            pdf_mentions_yolov8s = "YOLOv8s-CarDD" in pdf_text
            pdf_has_verdict_page = "Final Claim Verdict and Decision Summary" in pdf_text
            receipt_has_verdict = "Final Claim Verdict Decision Summary" in receipt_text

            # Negative tests: empty, corrupt, and unsupported-extension image rejection
            empty_res = client.post(
                "/api/claims",
                data={
                    "claimant_name": "Bad",
                    "policy_number": "POL-BAD",
                    "vehicle_number": "MH-00-00",
                    "accident_date": "2026-12-05",
                    "claim_description": "Bad image test",
                    "policy_document": (io.BytesIO(b"%PDF-1.4 ok"), "p.pdf"),
                    "claim_form": (io.BytesIO(b"%PDF-1.4 ok"), "c.pdf"),
                    "invoice_document": (io.BytesIO(b"%PDF-1.4 ok"), "i.pdf"),
                    "vehicle_image": (io.BytesIO(b""), "empty.jpg"),
                },
                content_type="multipart/form-data",
            )
            corrupt_res = client.post(
                "/api/claims",
                data={
                    "claimant_name": "Bad2",
                    "policy_number": "POL-BAD2",
                    "vehicle_number": "MH-00-01",
                    "accident_date": "2026-12-05",
                    "claim_description": "Corrupt image test",
                    "policy_document": (io.BytesIO(b"%PDF-1.4 ok"), "p.pdf"),
                    "claim_form": (io.BytesIO(b"%PDF-1.4 ok"), "c.pdf"),
                    "invoice_document": (io.BytesIO(b"%PDF-1.4 ok"), "i.pdf"),
                    "vehicle_image": (io.BytesIO(b"not_a_jpeg_payload"), "bad.jpg"),
                },
                content_type="multipart/form-data",
            )
            invalid_ext_res = client.post(
                "/api/claims",
                data={
                    "claimant_name": "Bad3",
                    "policy_number": "POL-BAD3",
                    "vehicle_number": "MH-00-02",
                    "accident_date": "2026-12-05",
                    "claim_description": "Invalid ext image test",
                    "policy_document": (io.BytesIO(b"%PDF-1.4 ok"), "p.pdf"),
                    "claim_form": (io.BytesIO(b"%PDF-1.4 ok"), "c.pdf"),
                    "invoice_document": (io.BytesIO(b"%PDF-1.4 ok"), "i.pdf"),
                    "vehicle_image": (io.BytesIO(b"MZ_executable"), "bad.exe"),
                },
                content_type="multipart/form-data",
            )

            close_engine()

            ver_sum_json = ver_summary_res.get_json() or {}
            ver_json = ver_res.get_json() or {}
            verdict_json = verdict_res.get_json() or {}
            ready_json = ready_res.get_json() or {}

            return {
                "device_mode": device_mode,
                "health_http": health_res.status_code,
                "ready_http": ready_res.status_code,
                "ready_details": ready_json.get("details"),
                "vision_status_http": status_res.status_code,
                "vision_status": {
                    "status": status_json.get("status"),
                    "model_available": status_json.get("model_available"),
                    "model_name": status_json.get("model_name"),
                    "model_architecture": status_json.get("model_architecture"),
                    "dataset": status_json.get("dataset"),
                    "model_path": status_json.get("model_path"),
                    "device": status_json.get("device"),
                    "classes": status_json.get("classes"),
                },
                "claim_id": cid,
                "submit_http": submit_res.status_code,
                "policy_lookup_http": lookup_res.status_code,
                "evidence_http": evidence_res.status_code,
                "evidence_bytes": evidence_len,
                "extracted_ocr_http": extracted_res.status_code,
                "extracted_fields_count": len(extracted_json.get("fields", [])),
                "analyze_damage_http": dmg_res.status_code,
                "analyze_damage_model_name": dmg_res.get_json()["analysis"].get("model_name"),
                "analyze_damage_total_detections": dmg_res.get_json()["analysis"]["total_detections"],
                "analyze_damage_categories": dmg_res.get_json()["analysis"]["damage_categories"],
                "analyze_nlp_http": nlp_res.status_code,
                "verify_cross_source_http": ver_res.status_code,
                "verdict_summary_http": ver_summary_res.status_code,
                "verdict_http": verdict_res.status_code,
                "verification_status": (
                    ver_sum_json.get("overall_status")
                    or ver_json.get("verification_status")
                    or ver_json.get("verification", {}).get("overall_status")
                ),
                "final_verdict": verdict_json.get("final_verdict"),
                "fraud_risk_level": (verdict_json.get("verdict") or {}).get("fraud_risk_level"),
                "consistency_score": ver_sum_json.get("consistency_score"),
                "annotated_image_http": ann_res.status_code,
                "annotated_image_bytes": ann_len,
                "receipt_pdf_http": receipt_res.status_code,
                "receipt_pdf_bytes": receipt_len,
                "receipt_pdf_magic": receipt_magic,
                "receipt_has_verdict": receipt_has_verdict,
                "pdf_report_http": pdf_res.status_code,
                "pdf_report_bytes": pdf_len,
                "pdf_magic": pdf_magic,
                "pdf_mentions_yolov8s": pdf_mentions_yolov8s,
                "pdf_has_verdict_page": pdf_has_verdict_page,
                "empty_upload_http": empty_res.status_code,
                "corrupt_upload_http": corrupt_res.status_code,
                "invalid_ext_upload_http": invalid_ext_res.status_code,
            }
    finally:
        VehicleDamageDetector._instance = None
        if prev_env_dev is None:
            os.environ.pop("DAMAGE_MODEL_DEVICE", None)
        else:
            os.environ["DAMAGE_MODEL_DEVICE"] = prev_env_dev


def benchmark_detector(
    model_path: Path,
    device: str,
    samples: list[dict],
    warmup_paths: list[Path],
    conf_threshold: float = 0.15,
    iou_threshold: float = 0.45,
) -> tuple[dict, list[dict]]:
    """Benchmark VehicleDamageDetector latency, VRAM, confidence distribution, and class behavior."""
    detector = VehicleDamageDetector(model_path=model_path, device=device)
    assert detector.is_model_available(), f"Failed to load detector for {model_path} on {device}"

    is_cuda = device != "cpu" and torch.cuda.is_available()
    if is_cuda:
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats(0)

    for wp in warmup_paths:
        detector.detect_damage(wp, conf_threshold=conf_threshold, iou_threshold=iou_threshold)
    if is_cuda:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats(0)

    wall_times_ms: list[float] = []
    yolo_times_ms: list[float] = []
    all_confs: list[float] = []
    class_counts: Counter = Counter()
    class_confs: dict[str, list[float]] = defaultdict(list)
    zero_det_images = 0
    per_image_records: list[dict] = []

    for item in samples:
        if is_cuda:
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        res = detector.detect_damage(item["path"], conf_threshold=conf_threshold, iou_threshold=iou_threshold)
        if is_cuda:
            torch.cuda.synchronize()
        t1 = time.perf_counter()

        wall_ms = (t1 - t0) * 1000.0
        wall_times_ms.append(wall_ms)
        yolo_times_ms.append(res["processing_time_ms"])
        if res["total_detections"] == 0:
            zero_det_images += 1

        for d in res["detections"]:
            c = float(d["confidence"])
            cat = d["category"]
            all_confs.append(c)
            class_counts[cat] += 1
            class_confs[cat].append(c)

        per_image_records.append(
            {
                "filename": item["filename"],
                "primary_class": item["primary_class"],
                "gt_classes": item["gt_classes"],
                "total_detections": res["total_detections"],
                "damage_categories": res["damage_categories"],
                "highest_confidence": res["highest_confidence"],
                "wall_ms": round(wall_ms, 2),
                "detections": res["detections"],
            }
        )

    sorted_wall = sorted(wall_times_ms)
    p95_idx = min(len(sorted_wall) - 1, int(round(0.95 * (len(sorted_wall) - 1))))

    hist = {
        "[0.15, 0.30)": sum(1 for c in all_confs if 0.15 <= c < 0.30),
        "[0.30, 0.50)": sum(1 for c in all_confs if 0.30 <= c < 0.50),
        "[0.50, 0.75)": sum(1 for c in all_confs if 0.50 <= c < 0.75),
        "[0.75, 1.00]": sum(1 for c in all_confs if 0.75 <= c <= 1.00),
    }

    sorted_confs = sorted(all_confs)
    c_p95_idx = min(len(sorted_confs) - 1, int(round(0.95 * (len(sorted_confs) - 1)))) if sorted_confs else 0

    class_stats = {}
    for cid in range(6):
        cname = CARDD_CLASS_NAMES[cid]
        clist = class_confs.get(cname, [])
        class_stats[cname] = {
            "count": class_counts.get(cname, 0),
            "mean_conf": round(statistics.mean(clist), 4) if clist else 0.0,
            "max_conf": round(max(clist), 4) if clist else 0.0,
        }

    summary = {
        "model_path": str(model_path),
        "device": device,
        "num_images": len(samples),
        "conf_threshold": conf_threshold,
        "iou_threshold": iou_threshold,
        "wall_latency_mean_ms": round(statistics.mean(wall_times_ms), 2),
        "wall_latency_median_ms": round(statistics.median(wall_times_ms), 2),
        "wall_latency_p95_ms": round(sorted_wall[p95_idx], 2),
        "detector_reported_mean_ms": round(statistics.mean(yolo_times_ms), 2),
        "cuda_peak_alloc_mib": round(torch.cuda.max_memory_allocated(0) / (1024 ** 2), 2) if is_cuda else None,
        "cuda_peak_reserved_mib": round(torch.cuda.max_memory_reserved(0) / (1024 ** 2), 2) if is_cuda else None,
        "total_detections": len(all_confs),
        "zero_detection_images": zero_det_images,
        "confidence_stats": {
            "min": round(min(all_confs), 4) if all_confs else 0.0,
            "mean": round(statistics.mean(all_confs), 4) if all_confs else 0.0,
            "median": round(statistics.median(all_confs), 4) if all_confs else 0.0,
            "p95": round(sorted_confs[c_p95_idx], 4) if all_confs else 0.0,
            "max": round(max(all_confs), 4) if all_confs else 0.0,
            "histogram": hist,
        },
        "class_wise_behavior": class_stats,
    }
    return summary, per_image_records


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SAMPLE_OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Hashes
    hashes = {
        "exp04_integrated": sha256_file(EXP04_PT),
        "baseline_yolov8n": sha256_file(BASELINE_N_PT),
        "phase5_worktree": sha256_file(PHASE5_PT),
        "phase5_production": sha256_file(PROD_PHASE5_PT),
    }

    # 2. Representative CarDD_4000/val images (5 per class = 30 total; no test split access)
    samples = select_representative_val_images(per_class=5)
    assert len(samples) == 30, f"Expected 30 val images, got {len(samples)}"
    all_val = sorted(VAL_IMAGES_DIR.glob("*.jpg"))
    used_names = {s["filename"] for s in samples}
    warmup_paths = [p for p in all_val if p.name not in used_names][:5]

    # 3. API Workflow Checks (CPU default + CUDA)
    api_cpu = run_api_workflow_check("cpu", samples[0]["path"])
    api_cuda = run_api_workflow_check("0", samples[0]["path"])

    # 4. Graceful error handling check (nonexistent path + temp corrupt file + fallback wrapper behavior)
    fallback_detector = VehicleDamageDetector(model_path=Path("nonexistent_dir/missing.pt"), device="cpu")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as corrupt_tmp:
        bad_pt = Path(corrupt_tmp) / "corrupt_yolov8s.pt"
        bad_pt.write_bytes(b"NOT_A_VALID_PYTORCH_CHECKPOINT")
        temp_corrupt_detector = VehicleDamageDetector(model_path=bad_pt, device="cpu")

    from unittest.mock import patch
    with patch("backend.services.vision.damage_detector.VehicleDamageDetector._resolve_model_path", return_value=None):
        missing_detector = VehicleDamageDetector()
    with patch("backend.services.vision.damage_detector.YOLO", side_effect=RuntimeError("corrupt weight file")):
        corrupt_detector = VehicleDamageDetector()

    error_handling = {
        "explicit_missing_path_resolved_to_fallback_candidate": str(fallback_detector.model_path),
        "temp_corrupt_file_graceful_fallback": {
            "model_available": temp_corrupt_detector.is_model_available(),
            "model_name": temp_corrupt_detector.model_name,
            "model_architecture": temp_corrupt_detector.model_architecture,
            "detection_method": temp_corrupt_detector.detection_method,
        },
        "no_checkpoint_found_graceful_fallback": {
            "model_available": missing_detector.is_model_available(),
            "model_name": missing_detector.model_name,
            "model_architecture": missing_detector.model_architecture,
            "detection_method": missing_detector.detection_method,
        },
        "corrupt_checkpoint_graceful_fallback": {
            "model_available": corrupt_detector.is_model_available(),
            "model_name": corrupt_detector.model_name,
            "model_architecture": corrupt_detector.model_architecture,
            "detection_method": corrupt_detector.detection_method,
        },
    }

    # 5. Benchmarks: EXP-04 (CPU & CUDA) vs YOLOv8n Baseline (CPU & CUDA)
    exp04_cpu_sum, exp04_cpu_recs = benchmark_detector(EXP04_PT, "cpu", samples, warmup_paths)
    exp04_cuda_sum, exp04_cuda_recs = benchmark_detector(EXP04_PT, "0", samples, warmup_paths)
    base_cpu_sum, base_cpu_recs = benchmark_detector(BASELINE_N_PT, "cpu", samples, warmup_paths)
    base_cuda_sum, _ = benchmark_detector(BASELINE_N_PT, "0", samples, warmup_paths)

    # 6. Save annotated comparison predictions for 1 representative sample per class (first per class)
    seen_cls: set[str] = set()
    sample_comparisons: list[dict] = []
    for i, item in enumerate(samples):
        pcls = item["primary_class"]
        if pcls in seen_cls:
            continue
        seen_cls.add(pcls)
        rec_new = exp04_cpu_recs[i]
        rec_old = base_cpu_recs[i]
        create_annotated_image(
            item["path"], rec_old["detections"], output_path=SAMPLE_OUT_DIR / f"baseline_n_{item['filename']}"
        )
        create_annotated_image(
            item["path"], rec_new["detections"], output_path=SAMPLE_OUT_DIR / f"exp04_s_{item['filename']}"
        )
        sample_comparisons.append(
            {
                "primary_class": pcls,
                "filename": item["filename"],
                "gt_classes": item["gt_classes"],
                "baseline_yolov8n": {
                    "total_detections": rec_old["total_detections"],
                    "categories": rec_old["damage_categories"],
                    "highest_confidence": rec_old["highest_confidence"],
                    "top3": rec_old["detections"][:3],
                },
                "exp04_yolov8s": {
                    "total_detections": rec_new["total_detections"],
                    "categories": rec_new["damage_categories"],
                    "highest_confidence": rec_new["highest_confidence"],
                    "top3": rec_new["detections"][:3],
                },
            }
        )

    payload = {
        "hashes": hashes,
        "representative_val_set": {
            "source": str(VAL_IMAGES_DIR),
            "num_images": len(samples),
            "per_class_quota": 5,
            "files": [s["filename"] for s in samples],
        },
        "api_workflows": {
            "cpu": api_cpu,
            "cuda": api_cuda,
        },
        "error_handling": error_handling,
        "benchmarks_30_val_images": {
            "exp04_yolov8s_cpu": exp04_cpu_sum,
            "exp04_yolov8s_cuda": exp04_cuda_sum,
            "baseline_yolov8n_cpu": base_cpu_sum,
            "baseline_yolov8n_cuda": base_cuda_sum,
        },
        "representative_6class_samples": sample_comparisons,
    }
    (OUT_DIR / "reconciled_e2e_audit.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("Reconciled EXP-04 E2E audit JSON saved:", OUT_DIR / "reconciled_e2e_audit.json")
    print("EXP04 CPU :", json.dumps({k: exp04_cpu_sum[k] for k in ["wall_latency_mean_ms", "wall_latency_p95_ms", "total_detections"]}))
    print("EXP04 CUDA:", json.dumps({k: exp04_cuda_sum[k] for k in ["wall_latency_mean_ms", "wall_latency_p95_ms", "cuda_peak_alloc_mib", "cuda_peak_reserved_mib", "total_detections"]}))
    print("BASE CPU  :", json.dumps({k: base_cpu_sum[k] for k in ["wall_latency_mean_ms", "wall_latency_p95_ms", "total_detections"]}))
    print("BASE CUDA :", json.dumps({k: base_cuda_sum[k] for k in ["wall_latency_mean_ms", "wall_latency_p95_ms", "cuda_peak_alloc_mib", "cuda_peak_reserved_mib", "total_detections"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
