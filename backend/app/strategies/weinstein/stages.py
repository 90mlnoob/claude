"""Conservative, rule-based Weinstein stage classification.

Uses the stored 30-week moving average and its four-week percentage slope.
Because Stage 1 vs Stage 3 is context-sensitive, the classifier exposes its
thresholds and labels borderline/conflicting cases TRANSITION rather than
pretending the stage can be known with certainty from one indicator.
"""
from __future__ import annotations

from typing import Any

STRATEGY_CODE = "WEINSTEIN_STAGE_ANALYSIS"
CALCULATION_VERSION = "1.0.0"


def _number(row: dict[str, Any], key: str) -> float | None:
    value = row.get(key)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def classify_weinstein_stage(
    snapshot: dict[str, Any],
    *,
    rising_slope_pct: float = 1.0,
    falling_slope_pct: float = -1.0,
    near_ma_band_pct: float = 3.0,
    weak_high_distance_pct: float = -20.0,
    minimum_weekly_history_bars: int = 34,
) -> dict[str, Any]:
    """Classify Stage 1/2/3/4 or TRANSITION from one EOD snapshot."""
    close = _number(snapshot, "close")
    ma30 = _number(snapshot, "weekly_sma_30")
    slope = _number(snapshot, "weekly_sma_30_slope_4w_pct")
    high_distance = _number(snapshot, "pct_from_52w_high")
    weekly_bars = int(snapshot.get("weekly_history_bars") or 0)

    if close is None or ma30 is None or slope is None or weekly_bars < minimum_weekly_history_bars:
        missing = []
        if close is None:
            missing.append("close")
        if ma30 is None:
            missing.append("30-week moving average")
        if slope is None:
            missing.append("four-week 30-week MA slope")
        if weekly_bars < minimum_weekly_history_bars:
            missing.append(f"at least {minimum_weekly_history_bars} weekly observations")
        return {
            "strategy_code": STRATEGY_CODE,
            "status": "NOT_EVALUABLE",
            "score": None,
            "stage": None,
            "conditions": [],
            "summary": "Insufficient data: " + ", ".join(missing),
            "calculation_version": CALCULATION_VERSION,
        }

    distance_ma_pct = ((close / ma30) - 1.0) * 100.0
    if slope >= rising_slope_pct and close > ma30:
        stage = "STAGE_2"
        summary = "30-week average is rising and price is above it: advancing phase."
        score = 100.0
    elif slope <= falling_slope_pct and close < ma30:
        stage = "STAGE_4"
        summary = "30-week average is falling and price is below it: declining phase."
        score = 0.0
    elif abs(slope) < rising_slope_pct and abs(distance_ma_pct) <= near_ma_band_pct:
        # A flat average near price is a base/distribution zone. Use position
        # in the 52-week range as a transparent heuristic, not a definitive fact.
        if high_distance is not None and high_distance <= weak_high_distance_pct:
            stage = "STAGE_1"
            summary = "30-week average is flat and price is weak in its 52-week range: potential basing phase."
            score = 35.0
        else:
            stage = "STAGE_3"
            summary = "30-week average is flat near price after a relatively strong range position: potential topping phase."
            score = 55.0
    elif slope >= rising_slope_pct and close <= ma30:
        stage = "TRANSITION"
        summary = "30-week average is rising but price is below it: possible pullback or failed advance."
        score = 65.0
    elif slope <= falling_slope_pct and close >= ma30:
        stage = "TRANSITION"
        summary = "30-week average is falling but price is above it: possible recovery attempt."
        score = 40.0
    else:
        stage = "TRANSITION"
        summary = "Price and 30-week average do not meet a decisive stage rule."
        score = 50.0

    conditions = [
        {"name": "weekly_sma_30_slope_4w_pct", "value": slope,
         "threshold": f"Stage 2 >= {rising_slope_pct:.2f}%; Stage 4 <= {falling_slope_pct:.2f}%"},
        {"name": "close_vs_weekly_sma_30_pct", "value": round(distance_ma_pct, 4),
         "threshold": f"above/below 30-week MA; near band +/-{near_ma_band_pct:.2f}%"},
        {"name": "pct_from_52w_high", "value": high_distance,
         "threshold": f"Stage 1 heuristic <= {weak_high_distance_pct:.2f}%"},
        {"name": "weekly_history_bars", "value": weekly_bars, "threshold": f">= {minimum_weekly_history_bars}"},
    ]
    return {
        "strategy_code": STRATEGY_CODE,
        "status": stage,
        "score": score,
        "stage": stage,
        "conditions": conditions,
        "summary": summary,
        "calculation_version": CALCULATION_VERSION,
    }
