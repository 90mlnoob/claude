from datetime import date, timedelta

from app.market.rs_blue_dot import calculate_blue_dots


def _rows():
    start = date(2025, 1, 1)
    benchmark = []
    stocks = []
    for i in range(261):
        day = start + timedelta(days=i)
        benchmark_close = 125.0 if i == 100 else 100.0
        benchmark.append({"trade_date": day, "close": benchmark_close})
        price = 100.0
        if i == 100:
            price = 120.0  # Prior stock-price high, but benchmark also rose.
        if i == 259:
            price = 115.0  # RS line reaches a new high before price does.
        if i == 260:
            price = 114.0
        stocks.append({"trade_date": day, "symbol": "LEADER", "close": price})
    return stocks, benchmark


def test_blue_dot_detects_recent_rs_high_before_price_high():
    stocks, benchmark = _rows()
    result = calculate_blue_dots(stocks, benchmark, active_sessions=10)
    assert len(result) == 1
    assert result[0]["symbol"] == "LEADER"
    assert result[0]["status"] == "BLUE_DOT"
    assert result[0]["sessions_since_rs_high"] == 1
    assert result[0]["price_below_own_252_session_high"] is True


def test_blue_dot_expires_after_active_window():
    stocks, benchmark = _rows()
    # Move the RS-line high outside the configured recent-event window.
    for i, row in enumerate(stocks):
        if i >= 256:
            # Keep the RS line flat below its earlier high; do not create a
            # replacement breakout inside the active window.
            row["close"] = 100.0
    result = calculate_blue_dots(stocks, benchmark, active_sessions=5)
    assert result[0]["status"] == "INACTIVE"


def test_blue_dot_requires_full_lookback():
    stocks, benchmark = _rows()
    result = calculate_blue_dots(stocks[:100], benchmark[:100])
    assert result[0]["status"] == "NOT_EVALUABLE"


def test_not_evaluable_exposes_partial_history_without_zero_fallbacks():
    stocks, benchmark = _rows()
    result = calculate_blue_dots(stocks[:40], benchmark[:40])
    row = result[0]
    assert row["status"] == "NOT_EVALUABLE"
    assert row["matched_sessions"] == 40
    assert row["required_sessions"] == 261
    assert row["price_close"] == 100.0
    assert row["price_lookback_high"] == 100.0
    assert row["rs_line"] == 1.0
