"""Cross-Source Verification and Intelligent Claim Validation Package (Phase 7)."""

from backend.services.verification.rules import (
    STATUS_MATCH,
    STATUS_MISMATCH,
    STATUS_MISSING_IN_SOURCE,
    STATUS_INCONCLUSIVE,
    STATUS_NOT_VISUALLY_CONFIRMED,
    STATUS_VISUAL_ONLY_FINDING,
    STATUS_POTENTIAL_DISCREPANCY,
    STATUS_NOT_PRESENT,
    STATUS_NOT_APPLICABLE,
    STATUS_EXTRACTION_ERROR,
    STATUS_NEEDS_REVIEW,
    SEVERITY_LOW,
    SEVERITY_MEDIUM,
    SEVERITY_HIGH,
    SEVERITY_CRITICAL,
    OVERALL_CONSISTENT,
    OVERALL_REVIEW_REQUIRED,
    OVERALL_INSUFFICIENT_EVIDENCE,
    DECISION_SUPPORT_DISCLAIMER,
)
from backend.services.verification.field_comparator import (
    normalize_name,
    compare_names,
    normalize_vehicle_reg,
    compare_vehicle_registrations,
    normalize_date,
    compare_dates,
    parse_policy_period,
    compare_policy_validity,
    normalize_policy_num,
    compare_policy_numbers,
    normalize_amount,
    compare_amounts,
)
from backend.services.verification.damage_comparator import (
    compare_narrative_vs_vision,
    compare_invoice_vs_damage,
)
from backend.services.verification.scoring import (
    compute_verification_score_and_summary,
)
from backend.services.verification.service import (
    ClaimVerificationService,
    VerificationPipelineError,
)
<<<<<<< HEAD
from backend.services.verification.verdict import (
    ALL_FINAL_VERDICTS,
    FinalVerdictEngine,
    VERDICT_ACCEPTED,
    VERDICT_MANUAL_REVIEW,
    VERDICT_NOT_ACCEPTED,
)

__all__ = [
    "ALL_FINAL_VERDICTS",
    "VERDICT_ACCEPTED",
    "VERDICT_MANUAL_REVIEW",
    "VERDICT_NOT_ACCEPTED",
    "FinalVerdictEngine",
=======

__all__ = [
>>>>>>> 966374a25445d52ababbc016f7a39246a8f6ce89
    "STATUS_MATCH",
    "STATUS_MISMATCH",
    "STATUS_MISSING_IN_SOURCE",
    "STATUS_INCONCLUSIVE",
    "STATUS_NOT_VISUALLY_CONFIRMED",
    "STATUS_VISUAL_ONLY_FINDING",
    "STATUS_POTENTIAL_DISCREPANCY",
    "STATUS_NOT_PRESENT",
    "STATUS_NOT_APPLICABLE",
    "STATUS_EXTRACTION_ERROR",
    "STATUS_NEEDS_REVIEW",
    "SEVERITY_LOW",
    "SEVERITY_MEDIUM",
    "SEVERITY_HIGH",
    "SEVERITY_CRITICAL",
    "OVERALL_CONSISTENT",
    "OVERALL_REVIEW_REQUIRED",
    "OVERALL_INSUFFICIENT_EVIDENCE",
    "DECISION_SUPPORT_DISCLAIMER",
    "normalize_name",
    "compare_names",
    "normalize_vehicle_reg",
    "compare_vehicle_registrations",
    "normalize_date",
    "compare_dates",
    "parse_policy_period",
    "compare_policy_validity",
    "normalize_policy_num",
    "compare_policy_numbers",
    "normalize_amount",
    "compare_amounts",
    "compare_narrative_vs_vision",
    "compare_invoice_vs_damage",
    "compute_verification_score_and_summary",
    "ClaimVerificationService",
    "VerificationPipelineError",
]
