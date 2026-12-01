from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, insert, select
from sqlalchemy.pool import StaticPool

from app.indicators.engine import indicator_snapshots
from app.data.bhavcopy import daily_ohlcv
from app.strategies.engine import metadata, strategy_runs, strategy_signals, compute_strategies


def _dates(count: int):
    values = []
    current = date(2026, 1, 1)
    while len(values) < count:
        if current.weekday() < 5:
            values.append(current)
        current += timedelta(days=1)
    return values


def test_strategy_engine_persists_point_in_time_results():
    engine = create_engine("sqlite:///:memory:")
    indicator_snapshots.create(engine)
    daily_ohlcv.create(engine)
    metadata.create_all(engine)
    dates = _dates(45)
    rows = []
    for idx, trade_date in enumerate(dates):
        close = 150 + idx * 0.5
        rows.append({
            "trade_date": trade_date, "symbol": "AAA", "series": "EQ",
            "price_basis": "RAW", "close": close,
            "sma_20": close - 3, "sma_50": close - 5,
            "sma_100": close - 8, "sma_150": close - 10,
            "sma_200": close - 12 + idx * 0.02,
            "weekly_sma_30": close - 8,
            "weekly_sma_30_slope_4w_pct": 2.0,
            "rsi_14": 65, "macd_line": 1, "macd_signal": 0.5,
            "macd_histogram": 0.5, "atr_14": 2, "atr_14_pct": 1.2,
            "high_52w": close + 5, "low_52w": close - 50,
            "pct_from_52w_high": -3, "pct_above_52w_low": 40,
            "avg_volume_20": 100000, "volume_ratio_20": 1.2,
            "relative_strength_63": 4, "relative_strength_126": 8,
            "relative_strength_252": 12, "relative_strength_composite": 9,
            "rs_percentile": 85, "history_bars": 260,
            "weekly_history_bars": 45, "benchmark_code": "NIFTY_500",
            "calculation_version": "test", "calculated_at": datetime(2026, 11, 1),
        })
    with engine.begin() as conn:
        conn.execute(insert(indicator_snapshots), rows)

    result = compute_strategies(engine, end=dates[-1])
    assert result["results"]["MINERVINI"]["rows_evaluated"] == 45
    assert result["results"]["WEINSTEIN"]["rows_evaluated"] == 45
    assert result["results"]["TRADERLION_RS"]["rows_evaluated"] == 45
    assert result["results"]["VCP"]["rows_evaluated"] == 45

    with engine.connect() as conn:
        signals = conn.execute(select(strategy_signals)).mappings().all()
        runs = conn.execute(select(strategy_runs)).mappings().all()
    assert len(signals) == 180
    assert len(runs) == 4
    latest_minervini = next(
        row for row in signals
        if row["signal_date"] == dates[-1] and row["strategy_code"] == "MINERVINI_TREND_TEMPLATE"
    )
    latest_weinstein = next(
        row for row in signals
        if row["signal_date"] == dates[-1] and row["strategy_code"] == "WEINSTEIN_STAGE_ANALYSIS"
    )
    assert latest_minervini["status"] == "PASS"
    assert latest_weinstein["stage"] == "STAGE_2"
    assert len(latest_minervini["conditions_json"]) == 8


def test_strategy_range_rebuild_only_writes_requested_dates():
    engine = create_engine("sqlite:///:memory:")
    indicator_snapshots.create(engine)
    metadata.create_all(engine)
    dates = _dates(30)
    rows = []
    for idx, trade_date in enumerate(dates):
        close = 100 + idx
        rows.append({
            "trade_date": trade_date, "symbol": "AAA", "series": "EQ",
            "price_basis": "RAW", "close": close,
            "sma_50": close - 2, "sma_150": close - 4, "sma_200": close - 6,
            "weekly_sma_30": close - 3, "weekly_sma_30_slope_4w_pct": 2,
            "pct_from_52w_high": -5, "pct_above_52w_low": 35,
            "rs_percentile": 80, "weekly_history_bars": 40,
            "history_bars": 260, "calculation_version": "test",
            "calculated_at": datetime(2026, 11, 1),
        })
    with engine.begin() as conn:
        conn.execute(insert(indicator_snapshots), rows)
    start = dates[-5]
    result = compute_strategies(engine, start=start, end=dates[-1], strategies=("WEINSTEIN",))
    assert result["results"]["WEINSTEIN"]["rows_evaluated"] == 5
    with engine.connect() as conn:
        count = conn.execute(select(strategy_signals.c.signal_date)).scalars().all()
    assert len(count) == 5


def test_vcp_engine_streams_raw_bars_and_persists_breakout():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    indicator_snapshots.create(engine)
    daily_ohlcv.create(engine)
    metadata.create_all(engine)
    dates = _dates(71)
    indicator_rows = []
    bar_rows = []
    for idx, trade_date in enumerate(dates):
        indicator_rows.append({
            "trade_date": trade_date, "symbol": "AAA", "series": "EQ",
            "price_basis": "RAW", "close": 100 + idx,
            "history_bars": idx + 1, "weekly_history_bars": 1,
            "calculation_version": "test", "calculated_at": datetime(2026, 11, 1),
        })
        if idx < 20:
            high, low, close, volume = 110.0, 100.0, 105.0, 1000
        elif idx < 70:
            contraction = (idx - 20) // 10
            high, low = [(110, 90), (109, 93), (107, 97), (106, 100), (105, 102)][contraction]
            close, volume = (high + low) / 2, (300 if idx >= 60 else 1000)
        else:
            high, low, close, volume = 200.0, 103.0, 107.0, 3000
        bar_rows.append({
            "trade_date": trade_date, "symbol": "AAA", "series": "EQ",
            "open": close, "high": high, "low": low, "close": close,
            "volume": volume, "source_format": "TEST",
            "ingested_at": datetime(2026, 11, 1),
        })
    with engine.begin() as conn:
        conn.execute(insert(indicator_snapshots), indicator_rows)
        conn.execute(insert(daily_ohlcv), bar_rows)

    result = compute_strategies(engine, end=dates[-1], strategies=("VCP",))
    assert result["results"]["VCP"]["rows_evaluated"] == 71
    with engine.connect() as conn:
        latest = conn.execute(select(strategy_signals).where(
            strategy_signals.c.strategy_code == "VCP_BREAKOUT",
            strategy_signals.c.signal_date == dates[-1],
        )).mappings().one()
    assert latest["status"] == "BREAKOUT", latest["conditions_json"]
