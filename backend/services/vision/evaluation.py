<<<<<<< HEAD
"""Evaluation summary and metrics reader for ClaimSense CarDD vehicle damage models."""
=======
"""Evaluation summary and metrics reader for Phase 5 CarDD vehicle damage model."""
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89

import json
from pathlib import Path
from typing import Dict, Any, Optional

from backend.utils.logger import setup_logger

logger = setup_logger("claimsense.vision.evaluation")


<<<<<<< HEAD
def get_model_evaluation_metrics(model_name: Optional[str] = None) -> Dict[str, Any]:
    """Reads empirical CarDD evaluation results from the reports directory.

    Args:
        model_name: Optional active model identifier (e.g. 'YOLOv8s-CarDD' or
            'YOLOv8n-CarDD'). When omitted, returns the historical Phase 5
            CarDD-300 report for backward compatibility with legacy tests.
    """
    repo_root = Path(__file__).resolve().parents[3]
    is_yolov8s = bool(model_name and ("yolov8s" in str(model_name).lower() or "exp04" in str(model_name).lower()))

    if is_yolov8s:
        candidate_paths = [
            repo_root / "reports" / "cardd4000" / "exp04_evaluation_results.json",
            repo_root / "static_benchmarks" / "cardd4000" / "exp04_evaluation_results.json",
            repo_root / "reports" / "phase5" / "evaluation_results.json",
            repo_root / "static_benchmarks" / "phase5" / "evaluation_results.json",
        ]
    else:
        candidate_paths = [
            repo_root / "reports" / "phase5" / "evaluation_results.json",
            repo_root / "static_benchmarks" / "phase5" / "evaluation_results.json",
            repo_root / "reports" / "vehicle_damage" / "evaluation_results.json",
        ]
=======
def get_model_evaluation_metrics() -> Dict[str, Any]:
    """Reads empirical CarDD evaluation results from the reports directory."""
    repo_root = Path(__file__).resolve().parents[3]
    candidate_paths = [
        repo_root / "reports" / "phase5" / "evaluation_results.json",
        repo_root / "reports" / "vehicle_damage" / "evaluation_results.json",
    ]
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89

    json_path = None
    for p in candidate_paths:
        if p.exists():
            json_path = p
            break

    if not json_path:
        logger.warning(f"Evaluation results not found in candidate paths: {[str(p) for p in candidate_paths]}")
        return {
            "status": "not_evaluated",
            "message": "Evaluation results file not yet generated.",
        }

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["status"] = "evaluated"
<<<<<<< HEAD
        data.setdefault(
            "benchmark_provenance",
            "static_precomputed_test_evaluation" if is_yolov8s else "historical_phase5_cardd300_test_evaluation",
        )
=======
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89
        return data
    except Exception as exc:
        logger.error(f"Error reading evaluation results from {json_path}: {exc}")
        return {
            "status": "error",
            "message": str(exc),
        }
