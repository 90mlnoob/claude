"""A conservative, explainable VCP approximation using trailing daily bars only.

Contractions are measured in consecutive 10-session windows. A setup requires
at least two strictly shrinking pullbacks, price near the prior 20-session
pivot, and volume dry-up. A breakout is confirmed only on the close and uses
prior-session pivot and prior-session average volume, avoiding same-day lookahead.
"""
from __future__ import annotations
from statistics import fmean
from typing import Any

STRATEGY_CODE = "VCP_BREAKOUT"
CALCULATION_VERSION = "1.0.0"


def evaluate_vcp(bars: list[dict[str, Any]], *, min_contractions: int = 2,
                 max_contractions: int = 4, window: int = 10,
                 max_setup_distance_pct: float = 5.0,
                 dryup_ratio: float = 0.70, breakout_volume_multiple: float = 1.5) -> dict[str, Any]:
    """Evaluate one symbol at the final bar in ``bars``; bars must be date-sorted."""
    def n(row: dict[str, Any], key: str) -> float | None:
        try:
            value = row.get(key)
            return None if value is None else float(value)
        except (TypeError, ValueError):
            return None

    if len(bars) < max(61, (max_contractions + 2) * window + 1):
        return _result("NOT_EVALUABLE", None, [], "Insufficient daily history for VCP windows.")
    current = bars[-1]
    close, volume = n(current, "close"), n(current, "volume")
    if close is None or volume is None:
        return _result("NOT_EVALUABLE", None, [], "Latest close or volume is missing.")

    # Prior 20-session high is the pivot; current bar is excluded.
    prior = bars[:-1]
    prior20 = prior[-20:]
    pivot = max(n(x, "high") for x in prior20 if n(x, "high") is not None)
    avg20 = fmean(n(x, "volume") for x in prior[-20:] if n(x, "volume") is not None)
    # Compare the most recent 10-session volume with the preceding 50 sessions.
    prior50 = prior[-60:-10]
    avg50 = fmean(n(x, "volume") for x in prior50 if n(x, "volume") is not None)

    # Build consecutive, non-overlapping 10-session contraction windows ending
    # immediately before today. Older-to-newer pullback depth must shrink.
    depths: list[float] = []
    available = prior[-(max_contractions * window):]
    if len(available) >= min_contractions * window:
        for offset in range(0, len(available) // window * window, window):
            segment = available[offset:offset + window]
            highs = [n(x, "high") for x in segment if n(x, "high") is not None]
            lows = [n(x, "low") for x in segment if n(x, "low") is not None]
            if highs and lows and max(highs) > 0:
                depths.append((max(highs) - min(lows)) / max(highs) * 100.0)
    # Focus on most recent configured contraction sequence.
    depths = depths[-max_contractions:]
    shrinking = len(depths) >= min_contractions and all(
        depths[i] > depths[i + 1] for i in range(len(depths) - 1)
    )
    recent_volume = [n(x, "volume") for x in prior[-10:] if n(x, "volume") is not None]
    dryup = None if not recent_volume or avg50 <= 0 else fmean(recent_volume) / avg50
    dryup_pass = None if dryup is None else dryup <= dryup_ratio
    distance = (close / pivot - 1.0) * 100.0 if pivot > 0 else None
    near_pivot = None if distance is None else -max_setup_distance_pct <= distance <= max_setup_distance_pct
    breakout = close > pivot and volume >= avg20 * breakout_volume_multiple if avg20 > 0 else False

    conditions = [
        {"name": "shrinking_contractions", "value": [round(x, 2) for x in depths],
         "threshold": f"{min_contractions}-{max_contractions} sequential windows, strictly shrinking", "passed": shrinking},
        {"name": "volume_dryup", "value": None if dryup is None else round(dryup, 3),
         "threshold": f"recent 10-session avg / prior 50-session avg <= {dryup_ratio:.2f}", "passed": dryup_pass},
        {"name": "price_near_pivot", "value": None if distance is None else round(distance, 2),
         "threshold": f"0% to {max_setup_distance_pct:.1f}% below prior 20-session high", "passed": near_pivot},
    ]
    unknown = any(c["passed"] is None for c in conditions)
    base_quality = not unknown and shrinking and dryup_pass is True
    setup = base_quality and near_pivot is True
    status = "NOT_EVALUABLE" if unknown else ("BREAKOUT" if breakout and base_quality else ("SETUP" if setup else "NO_SETUP"))
    details = conditions + [{"name": "breakout_confirmation", "value": {
        "close": round(close, 4), "prior_pivot": round(pivot, 4),
        "volume": volume, "prior_20d_avg_volume": round(avg20, 2)},
        "threshold": f"close > prior 20-session high and volume >= {breakout_volume_multiple:.2f}x prior 20-session average",
        "passed": breakout}]
    return _result(status, 100.0 if status == "BREAKOUT" else (75.0 if status == "SETUP" else 0.0),
                   details, f"VCP status: {status}; contraction depths={[round(x, 2) for x in depths]}%.")


def _result(status: str, score: float | None, conditions: list[dict[str, Any]], summary: str) -> dict[str, Any]:
    return {"strategy_code": STRATEGY_CODE, "status": status, "score": score,
            "stage": None, "conditions": conditions, "summary": summary,
            "calculation_version": CALCULATION_VERSION}
