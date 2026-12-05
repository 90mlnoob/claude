"""Explainable Minervini Trend Template evaluation.

The implementation evaluates the eight commonly used Trend Template rules
against a single point-in-time indicator snapshot. Missing inputs are UNKNOWN,
never silently converted to zero. This is a screening approximation, not a
claim of exact reproduction of any proprietary rating system.
"""
from __future__ import annotations

from typing import Any

STRATEGY_CODE = "MINERVINI_TREND_TEMPLATE"
CALCULATION_VERSION = "1.0.0"


def _number(row: dict[str, Any], key: str) -> float | None:
    value = row.get(key)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _criterion(
    name: str,
    value: Any,
    threshold: str,
    passed: bool | None,
    reason: str,
    *,
    missing_inputs: list[str] | None = None,
    reason_code: str | None = None,
) -> dict[str, Any]:
    condition = {
        "name": name,
        "value": value,
        "threshold": threshold,
        "passed": passed,
        "state": "UNKNOWN" if passed is None else ("PASS" if passed else "FAIL"),
        "reason": reason,
    }
    if passed is None:
        condition["reason_code"] = reason_code or "REQUIRED_INPUT_MISSING"
        condition["missing_inputs"] = missing_inputs or []
    return condition


def evaluate_minervini(
    snapshot: dict[str, Any],
    *,
    sma_200_20_sessions_ago: float | None,
    minimum_rs_percentile: float = 70.0,
    minimum_pct_above_52w_low: float = 25.0,
    maximum_pct_below_52w_high: float = 25.0,
) -> dict[str, Any]:
    """Evaluate eight Trend Template conditions for one stock/date."""
    close = _number(snapshot, "close")
    sma50 = _number(snapshot, "sma_50")
    sma150 = _number(snapshot, "sma_150")
    sma200 = _number(snapshot, "sma_200")
    pct_low = _number(snapshot, "pct_above_52w_low")
    pct_high = _number(snapshot, "pct_from_52w_high")
    rs_pct = _number(snapshot, "rs_percentile")
    missing_rs_components = [
        f"relative_strength_{period}"
        for period in (63, 126, 252)
        if _number(snapshot, f"relative_strength_{period}") is None
    ]

    conditions = [
        _criterion(
            "price_above_sma_150_and_200",
            close,
            "close > SMA150 and SMA200",
            None if close is None or sma150 is None or sma200 is None else close > sma150 and close > sma200,
            "Closing price must be above both the 150-day and 200-day averages.",
            missing_inputs=[key for key, value in (("close", close), ("sma_150", sma150), ("sma_200", sma200)) if value is None],
            reason_code="MISSING_PRICE_OR_MOVING_AVERAGE",
        ),
        _criterion(
            "sma_150_above_sma_200",
            None if sma150 is None or sma200 is None else round(sma150 - sma200, 6),
            "SMA150 > SMA200",
            None if sma150 is None or sma200 is None else sma150 > sma200,
            "The 150-day average must be above the 200-day average.",
            missing_inputs=[key for key, value in (("sma_150", sma150), ("sma_200", sma200)) if value is None],
            reason_code="MISSING_MOVING_AVERAGE",
        ),
        _criterion(
            "sma_200_trending_up",
            None if sma200 is None or sma_200_20_sessions_ago is None else round(sma200 - sma_200_20_sessions_ago, 6),
            "current SMA200 > SMA200 20 sessions earlier",
            None if sma200 is None or sma_200_20_sessions_ago is None else sma200 > sma_200_20_sessions_ago,
            "The 200-day average must be rising over approximately one trading month.",
            missing_inputs=[key for key, value in (("sma_200", sma200), ("sma_200_20_sessions_ago", sma_200_20_sessions_ago)) if value is None],
            reason_code=("MISSING_SMA_200" if sma200 is None else "INSUFFICIENT_SMA_200_LOOKBACK"),
        ),
        _criterion(
            "sma_50_above_sma_150_and_200",
            sma50,
            "SMA50 > SMA150 and SMA200",
            None if sma50 is None or sma150 is None or sma200 is None else sma50 > sma150 and sma50 > sma200,
            "The 50-day average must be above both long-term averages.",
            missing_inputs=[key for key, value in (("sma_50", sma50), ("sma_150", sma150), ("sma_200", sma200)) if value is None],
            reason_code="MISSING_MOVING_AVERAGE",
        ),
        _criterion(
            "price_above_sma_50",
            close,
            "close > SMA50",
            None if close is None or sma50 is None else close > sma50,
            "Closing price must be above the 50-day average.",
            missing_inputs=[key for key, value in (("close", close), ("sma_50", sma50)) if value is None],
            reason_code="MISSING_PRICE_OR_MOVING_AVERAGE",
        ),
        _criterion(
            "at_least_25_percent_above_52w_low",
            pct_low,
            f">= {minimum_pct_above_52w_low:.1f}%",
            None if pct_low is None else pct_low >= minimum_pct_above_52w_low,
            "Price must be sufficiently above its 52-week low.",
            missing_inputs=["pct_above_52w_low"] if pct_low is None else [],
            reason_code="MISSING_52W_LOW_INPUT",
        ),
        _criterion(
            "within_25_percent_of_52w_high",
            pct_high,
            f">= -{maximum_pct_below_52w_high:.1f}% from high",
            None if pct_high is None else pct_high >= -maximum_pct_below_52w_high,
            "Price must be within the configured distance of its 52-week high.",
            missing_inputs=["pct_from_52w_high"] if pct_high is None else [],
            reason_code="MISSING_52W_HIGH_INPUT",
        ),
        _criterion(
            "relative_strength_percentile",
            rs_pct,
            f">= {minimum_rs_percentile:.1f}",
            None if rs_pct is None else rs_pct >= minimum_rs_percentile,
            "Cross-sectional relative-strength percentile must meet the configured threshold.",
            missing_inputs=(missing_rs_components or ["rs_percentile"]) if rs_pct is None else [],
            reason_code=("MISSING_RS_COMPONENT" if missing_rs_components else "MISSING_RS_PERCENTILE"),
        ),
    ]

    known = [item for item in conditions if item["passed"] is not None]
    passed = sum(item["passed"] is True for item in conditions)
    unknown = sum(item["passed"] is None for item in conditions)
    failed = sum(item["passed"] is False for item in conditions)
    status = "NOT_EVALUABLE" if unknown else ("PASS" if failed == 0 else "FAIL")
    score = round((passed / len(conditions)) * 100.0, 2)
    return {
        "strategy_code": STRATEGY_CODE,
        "status": status,
        "score": score,
        "stage": None,
        "conditions": conditions,
        "summary": f"{passed}/8 conditions pass; {failed} fail; {unknown} unknown.",
        "known_conditions": len(known),
        "passed_conditions": passed,
        "failed_conditions": failed,
        "unknown_conditions": unknown,
        "calculation_version": CALCULATION_VERSION,
    }
