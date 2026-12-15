"""Point-in-time RS-line leadership events (O'Neil-style Blue Dot approximation).

RS line is stock close divided by NIFTY 50 close on matching sessions. A Blue
Dot is active when the RS line has made a rolling 252-session high within the
configured recent-session window while price remains below its own rolling
252-session high. This is a transparent approximation, not a vendor signal.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Iterable, Mapping


def calculate_blue_dots(
    stock_rows: Iterable[Mapping[str, Any]],
    benchmark_rows: Iterable[Mapping[str, Any]],
    *,
    as_of: date | None = None,
    lookback_sessions: int = 252,
    active_sessions: int = 10,
) -> list[dict[str, Any]]:
    """Calculate latest point-in-time Blue Dot state for each supplied symbol."""
    if lookback_sessions < 2:
        raise ValueError("lookback_sessions must be at least 2")
    if active_sessions < 1 or active_sessions > lookback_sessions:
        raise ValueError("active_sessions must be between 1 and lookback_sessions")

    benchmark = {
        row["trade_date"]: float(row["close"])
        for row in benchmark_rows
        if (as_of is None or row["trade_date"] <= as_of) and row.get("close") is not None
        and float(row["close"]) > 0
    }
    grouped: dict[str, list[tuple[date, float, float]]] = defaultdict(list)
    for row in stock_rows:
        trade_date = row["trade_date"]
        close = float(row["close"]) if row.get("close") is not None else 0.0
        bench_close = benchmark.get(trade_date)
        if (as_of is None or trade_date <= as_of) and close > 0 and bench_close:
            grouped[str(row["symbol"])].append((trade_date, close, close / bench_close))

    output = []
    required = lookback_sessions
    for symbol, observations in grouped.items():
        observations.sort(key=lambda item: item[0])
        if len(observations) < required:
            output.append({
                "symbol": symbol, "status": "NOT_EVALUABLE",
                "reason": "INSUFFICIENT_MATCHED_SESSIONS",
                "matched_sessions": len(observations),
            })
            continue

        window = observations[-required:]
        rs_values = [item[2] for item in window]
        price_values = [item[1] for item in window]
        current_rs = rs_values[-1]
        current_price = price_values[-1]
        rs_high = max(rs_values)
        price_high = max(price_values)
        rs_high_indices = [i for i, value in enumerate(rs_values) if value >= rs_high - 1e-12]
        last_rs_high_idx = rs_high_indices[-1]
        sessions_since_rs_high = len(window) - 1 - last_rs_high_idx
        price_below_own_high = current_price < price_high - 1e-10
        rs_new_high_recent = sessions_since_rs_high < active_sessions
        active = rs_new_high_recent and price_below_own_high

        output.append({
            "symbol": symbol,
            "status": "BLUE_DOT" if active else "INACTIVE",
            "as_of": window[-1][0].isoformat(),
            "rs_line": round(current_rs, 8),
            "rs_252_session_high": round(rs_high, 8),
            "rs_at_252_session_high": current_rs >= rs_high - 1e-12,
            "sessions_since_rs_high": sessions_since_rs_high,
            "price_close": round(current_price, 4),
            "price_252_session_high": round(price_high, 4),
            "price_below_own_252_session_high": price_below_own_high,
            "pct_below_price_52w_high": round((current_price / price_high - 1) * 100, 2),
            "lookback_sessions": lookback_sessions,
            "active_sessions": active_sessions,
            "matched_sessions": len(observations),
            "definition": "RS 252-session high within active window while price remains below its own 252-session high",
        })
    output.sort(key=lambda row: (
        row.get("status") != "BLUE_DOT",
        row.get("sessions_since_rs_high", 10**9),
        row["symbol"],
    ))
    return output
