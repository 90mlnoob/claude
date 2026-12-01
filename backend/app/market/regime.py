"""Point-in-time market breadth and regime classification."""
from __future__ import annotations
from collections import defaultdict
from datetime import date
from typing import Iterable, Mapping, Any


def classify_regime(*, pct_above_50: float | None, pct_above_150: float | None,
                    pct_above_200: float | None, index_above_50: bool | None,
                    index_above_200: bool | None, new_highs: int = 0,
                    new_lows: int = 0) -> dict[str, Any]:
    values = [pct_above_50, pct_above_150, pct_above_200]
    coverage = sum(v is not None for v in values)
    if coverage < 2 or index_above_50 is None or index_above_200 is None:
        return {"regime": "NOT_EVALUABLE", "score": None, "coverage": coverage,
                "summary": "Insufficient index or breadth history"}
    breadth = sum(v for v in values if v is not None) / coverage
    score = breadth * 0.65 + (100 if index_above_50 else 0) * 0.15 + (100 if index_above_200 else 0) * 0.20
    if new_highs + new_lows:
        score += max(-10.0, min(10.0, 10 * (new_highs-new_lows)/(new_highs+new_lows)))
    score = max(0.0, min(100.0, score))
    if score >= 70 and index_above_200:
        regime = "RISK_ON"
    elif score <= 35 or (not index_above_200 and (new_lows > new_highs * 1.5)):
        regime = "RISK_OFF"
    else:
        regime = "MIXED"
    return {"regime": regime, "score": round(score, 2), "coverage": coverage,
            "breadth_pct": round(breadth, 2), "new_highs": int(new_highs),
            "new_lows": int(new_lows), "summary": f"{regime}: breadth score {score:.1f}/100"}


def calculate_daily_breadth(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rows are one symbol/date indicator snapshots. Missing MAs are excluded, not zeroed."""
    grouped: dict[date, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["trade_date"]].append(row)
    result = []
    for day in sorted(grouped):
        items = grouped[day]
        def pct(field: str) -> float | None:
            valid = [r for r in items if r.get(field) is not None and r.get("close") is not None]
            return (100 * sum(float(r["close"]) > float(r[field]) for r in valid) / len(valid)) if valid else None
        result.append({"trade_date": day, "universe_count": len(items),
                       "pct_above_50": pct("sma_50"), "pct_above_150": pct("sma_150"),
                       "pct_above_200": pct("sma_200")})
    return result
