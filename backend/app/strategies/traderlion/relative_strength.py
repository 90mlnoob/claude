"""Deterministic relative-strength leadership screen (not a proprietary rating)."""
from __future__ import annotations
from typing import Any

STRATEGY_CODE = "TRADERLION_RS_LEADERSHIP"
CALCULATION_VERSION = "1.0.0"


def _num(row: dict[str, Any], key: str) -> float | None:
    try:
        value = row.get(key)
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def evaluate_rs_leadership(snapshot: dict[str, Any], *, prior_percentile: float | None,
                           minimum_percentile: float = 80.0,
                           require_positive_periods: bool = True) -> dict[str, Any]:
    """Screen strong RS rank and improving rank; all inputs are as-of the signal date."""
    percentile = _num(snapshot, "rs_percentile")
    rs63, rs126, rs252 = (_num(snapshot, f"relative_strength_{p}") for p in (63, 126, 252))
    periods = [rs63, rs126, rs252]
    missing_periods = [f"relative_strength_{p}" for p, value in zip((63, 126, 252), periods) if value is None]
    positive = None if missing_periods else all(v > 0 for v in periods)
    rising = None if percentile is None or prior_percentile is None else percentile >= prior_percentile

    percentile_reason = None
    if percentile is None:
        percentile_reason = "MISSING_RS_COMPONENT" if missing_periods else "MISSING_RS_PERCENTILE"
    rank_reason = ("MISSING_CURRENT_RS_PERCENTILE" if percentile is None
                   else "MISSING_PRIOR_RS_PERCENTILE") if rising is None else None

    conditions = [
        {"name": "rs_percentile", "value": percentile, "threshold": f">= {minimum_percentile:.1f}",
         "passed": None if percentile is None else percentile >= minimum_percentile,
         **({"reason_code": percentile_reason,
             "missing_inputs": missing_periods or ["rs_percentile"]} if percentile is None else {})},
        {"name": "rs_rank_not_falling", "value": None if rising is None else round(percentile-prior_percentile, 3),
         "threshold": "current percentile >= prior 20-session percentile", "passed": rising,
         **({"reason_code": rank_reason,
             "missing_inputs": (["rs_percentile"] if percentile is None else ["prior_rs_percentile"])} if rising is None else {})},
    ]
    if require_positive_periods:
        conditions.append({"name": "positive_rs_63_126_252", "value": periods,
                           "threshold": "all three relative returns > 0%", "passed": positive,
                           **({"reason_code": "MISSING_RS_COMPONENT",
                               "missing_inputs": missing_periods} if positive is None else {})})
    unknown = sum(c["passed"] is None for c in conditions)
    failed = sum(c["passed"] is False for c in conditions)
    passed = sum(c["passed"] is True for c in conditions)
    # A known mandatory failure is decisive even when another condition is unknown.
    # Reserve NOT_EVALUABLE for cases with no known failing condition.
    status = "FAIL" if failed else ("NOT_EVALUABLE" if unknown else "PASS")
    return {"strategy_code": STRATEGY_CODE, "status": status,
            "score": round(100*passed/len(conditions), 2), "stage": None,
            "conditions": conditions,
            "summary": f"{passed}/{len(conditions)} RS leadership conditions pass; {failed} fail; {unknown} unknown.",
            "calculation_version": CALCULATION_VERSION}
