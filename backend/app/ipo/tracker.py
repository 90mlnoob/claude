"""IPO/listing cohort analytics from effective-dated security master and EOD prices."""
from __future__ import annotations
from datetime import date
from typing import Mapping, Any, Iterable


def classify_listing(*, listing_date: date | None, as_of: date, board: str | None,
                     observations: int) -> dict[str, Any]:
    if listing_date is None:
        return {"cohort": "UNKNOWN_LISTING_DATE", "history_status": "NOT_EVALUABLE"}
    age = (as_of-listing_date).days
    min_obs = 20
    return {"cohort": (board or "UNKNOWN").upper(), "listing_date": listing_date,
            "listing_age_days": age, "history_observations": observations,
            "history_status": "SUFFICIENT" if observations >= min_obs else "INSUFFICIENT_HISTORY",
            "eligible_for_standard_screen": observations >= min_obs}


def calculate_listing_returns(bars: Iterable[Mapping[str, Any]], listing_date: date) -> dict[str, Any]:
    ordered = sorted((b for b in bars if b["trade_date"] >= listing_date), key=lambda b:b["trade_date"])
    if not ordered:
        return {"observations": 0, "listing_return_pct": None, "status": "NOT_EVALUABLE"}
    first, last = float(ordered[0]["close"]), float(ordered[-1]["close"])
    return {"observations": len(ordered), "first_close": first, "latest_close": last,
            "listing_return_pct": round((last/first-1)*100,2) if first else None,
            "status": "SUFFICIENT" if len(ordered)>=20 else "INSUFFICIENT_HISTORY"}
