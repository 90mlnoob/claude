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
    required = lookback_sessions + active_sessions - 1
    for symbol, observations in grouped.items():
        observations.sort(key=lambda item: item[0])
        if len(observations) < required:
            # Return whatever current matched data is available for diagnosis;
            # never invent zero prices for a symbol that lacks enough history.
            recent = observations[-lookback_sessions:]
            latest_observation = recent[-1] if recent else None
            output.append({
                "symbol": symbol, "status": "NOT_EVALUABLE",
                "reason": "INSUFFICIENT_MATCHED_SESSIONS",
                "matched_sessions": len(observations),
                "required_sessions": required,
                "as_of": latest_observation[0].isoformat() if latest_observation else None,
                "rs_line": round(latest_observation[2], 8) if latest_observation else None,
                "price_close": round(latest_observation[1], 4) if latest_observation else None,
                "price_lookback_high": round(max(item[1] for item in recent), 4) if recent else None,
                "data_note": "Only matched stock/benchmark sessions are counted; a partial price is diagnostic, not a Blue Dot evaluation.",
            })
            continue

        price_window = observations[-lookback_sessions:]
        current_price = price_window[-1][1]
        current_rs = price_window[-1][2]
        price_high = max(item[1] for item in price_window)

        # Evaluate whether an RS 252-session high actually occurred on any
        # of the most recent active_sessions dates. Each candidate event is
        # compared with its own trailing lookback, not merely the latest
        # truncated 252-session window.
        event_start = len(observations) - active_sessions
        last_event_idx = None
        event_rs_high = None
        for idx in range(event_start, len(observations)):
            window_start = idx - lookback_sessions + 1
            if window_start < 0:
                continue
            prior_rs_window = [item[2] for item in observations[window_start:idx]]
            prior_rs_high = max(prior_rs_window) if prior_rs_window else None
            current_rs_value = observations[idx][2]
            # A fresh high must exceed the prior 251 observations. Equality
            # with a flat/tied high is not a new leadership event.
            if prior_rs_high is not None and current_rs_value > prior_rs_high + 1e-12:
                last_event_idx = idx
                event_rs_high = current_rs_value

        sessions_since_rs_high = (
            len(observations) - 1 - last_event_idx if last_event_idx is not None else None
        )
        price_below_own_high = current_price < price_high - 1e-10
        active = last_event_idx is not None and price_below_own_high

        output.append({
            "symbol": symbol,
            "status": "BLUE_DOT" if active else "INACTIVE",
            "as_of": observations[-1][0].isoformat(),
            "rs_line": round(current_rs, 8),
            "rs_252_session_high_at_event": round(event_rs_high, 8) if event_rs_high is not None else None,
            "rs_high_event_within_active_window": last_event_idx is not None,
            "sessions_since_rs_high": sessions_since_rs_high,
            "price_close": round(current_price, 4),
            "price_252_session_high": round(price_high, 4),
            "price_below_own_252_session_high": price_below_own_high,
            "pct_below_price_52w_high": round((current_price / price_high - 1) * 100, 2),
            "lookback_sessions": lookback_sessions,
            "active_sessions": active_sessions,
            "matched_sessions": len(observations),
            "definition": "RS makes a rolling lookback-session high within the active window while price remains below its own rolling lookback-session high",
        })
    output.sort(key=lambda row: (
        row.get("status") != "BLUE_DOT",
        row.get("sessions_since_rs_high", 10**9),
        row["symbol"],
    ))
    return output
