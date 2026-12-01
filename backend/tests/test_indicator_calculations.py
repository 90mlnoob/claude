from datetime import date, timedelta

from app.indicators.calculations import assign_rs_percentiles, calculate_symbol_indicators


def trading_dates(count: int) -> list[date]:
    result = []
    current = date(2025, 1, 1)
    while len(result) < count:
        if current.weekday() < 5:
            result.append(current)
        current += timedelta(days=1)
    return result


def make_bars(symbol: str, dates: list[date], daily_growth: float) -> list[dict]:
    bars = []
    close = 100.0
    for trade_date in dates:
        close *= 1 + daily_growth
        bars.append({
            "trade_date": trade_date, "symbol": symbol, "series": "EQ",
            "open": close * 0.995, "high": close * 1.01,
            "low": close * 0.99, "close": close, "volume": 100_000,
        })
    return bars


def test_indicator_warmups_and_point_in_time_values():
    dates = trading_dates(260)
    bars = make_bars("FAST", dates, 0.004)
    benchmark = make_bars("NIFTY500", dates, 0.002)
    benchmark_rows = [{"trade_date": row["trade_date"], "close": row["close"]} for row in benchmark]

    result = calculate_symbol_indicators(bars, benchmark_rows)

    assert result[18]["sma_20"] is None
    assert result[19]["sma_20"] is not None
    assert result[49]["sma_50"] is not None
    assert result[199]["sma_200"] is not None
    assert result[13]["rsi_14"] is None
    assert result[14]["rsi_14"] == 100.0
    assert result[33]["macd_signal"] is not None
    assert result[13]["atr_14"] is not None
    assert result[250]["high_52w"] is None
    assert result[251]["high_52w"] is not None
    assert result[200]["weekly_sma_30"] is not None
    assert result[220]["weekly_sma_30_slope_4w_pct"] is not None
    assert result[63]["relative_strength_63"] is not None
    assert result[63]["relative_strength_63"] > 0
    assert result[126]["relative_strength_126"] > 0
    assert result[252]["relative_strength_252"] > 0
    assert result[20]["volume_ratio_20"] == 1.0


def test_relative_strength_requires_benchmark_history():
    dates = trading_dates(100)
    bars = make_bars("SHORT", dates, 0.003)
    result = calculate_symbol_indicators(bars, benchmark_bars=[])
    assert result[-1]["relative_strength_63"] is None
    assert result[-1]["relative_strength_composite"] is None
    assert result[-1]["rs_percentile"] is None


def test_cross_sectional_percentile_uses_average_ties():
    rows = [
        {"trade_date": date(2026, 1, 1), "relative_strength_composite": 1.0},
        {"trade_date": date(2026, 1, 1), "relative_strength_composite": 2.0},
        {"trade_date": date(2026, 1, 1), "relative_strength_composite": 2.0},
        {"trade_date": date(2026, 1, 1), "relative_strength_composite": 4.0},
    ]
    assign_rs_percentiles(rows)
    assert rows[0]["rs_percentile"] == 0.0
    assert rows[1]["rs_percentile"] == 50.0
    assert rows[2]["rs_percentile"] == 50.0
    assert rows[3]["rs_percentile"] == 100.0
