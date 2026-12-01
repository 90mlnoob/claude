from datetime import date, timedelta

from sqlalchemy import create_engine, insert, select

from app.data.bhavcopy import daily_ohlcv
from app.indicators.engine import (
    indicator_runs, indicator_snapshots, index_ohlcv,
    compute_and_store, metadata,
)


def _dates(count: int):
    output = []
    current = date(2025, 1, 1)
    while len(output) < count:
        if current.weekday() < 5:
            output.append(current)
        current += timedelta(days=1)
    return output


def test_compute_and_store_reads_sql_and_persists_snapshots():
    engine = create_engine("sqlite:///:memory:")
    daily_ohlcv.create(engine)
    metadata.create_all(engine)
    dates = _dates(260)
    with engine.begin() as conn:
        for symbol, growth in (("AAA", 0.004), ("BBB", 0.001)):
            close = 100.0
            rows = []
            for trade_date in dates:
                close *= 1 + growth
                rows.append({
                    "trade_date": trade_date, "symbol": symbol, "series": "EQ",
                    "isin": None, "open": close * 0.995, "high": close * 1.01,
                    "low": close * 0.99, "close": close, "last_price": close,
                    "previous_close": None, "volume": 100_000, "turnover_inr": None,
                    "trades": None, "source_format": "TEST", "ingested_at": __import__("datetime").datetime(2026, 1, 1),
                })
            conn.execute(insert(daily_ohlcv), rows)
        index_rows = []
        close = 100.0
        for trade_date in dates:
            close *= 1.002
            index_rows.append({
                "trade_date": trade_date, "index_code": "NIFTY_500",
                "open": close * 0.995, "high": close * 1.01, "low": close * 0.99,
                "close": close, "volume": None, "turnover_inr": None,
                "source_name": "fixture", "source_sha256": "a" * 64,
                "recorded_at": __import__("datetime").datetime(2026, 1, 1),
            })
        conn.execute(insert(index_ohlcv), index_rows)

    result = compute_and_store(engine, end=dates[-1], benchmark_code="NIFTY_500")
    assert result["status"] == "COMPLETED"
    assert result["symbols_processed"] == 2
    assert result["rows_written"] == 520
    with engine.connect() as conn:
        snapshots = conn.execute(select(indicator_snapshots).where(
            indicator_snapshots.c.trade_date == dates[-1]
        )).mappings().all()
        assert len(snapshots) == 2
        assert all(row["sma_200"] is not None for row in snapshots)
        assert all(row["relative_strength_252"] is not None for row in snapshots)
        assert all(row["rs_percentile"] is not None for row in snapshots)
        run = conn.execute(select(indicator_runs)).mappings().one()
        assert run["rows_written"] == 520


def test_compute_without_benchmark_marks_warning_and_null_rs():
    engine = create_engine("sqlite:///:memory:")
    daily_ohlcv.create(engine)
    metadata.create_all(engine)
    dates = _dates(30)
    rows = []
    close = 100.0
    for trade_date in dates:
        close *= 1.01
        rows.append({
            "trade_date": trade_date, "symbol": "AAA", "series": "EQ",
            "isin": None, "open": close, "high": close * 1.01,
            "low": close * 0.99, "close": close, "last_price": close,
            "previous_close": None, "volume": 1000, "turnover_inr": None,
            "trades": None, "source_format": "TEST", "ingested_at": __import__("datetime").datetime(2026, 1, 1),
        })
    with engine.begin() as conn:
        conn.execute(insert(daily_ohlcv), rows)
    result = compute_and_store(engine, end=dates[-1], benchmark_code="NIFTY_500")
    assert result["status"] == "COMPLETED_WITH_WARNINGS"
    with engine.connect() as conn:
        latest = conn.execute(select(indicator_snapshots).order_by(
            indicator_snapshots.c.trade_date.desc()
        ).limit(1)).mappings().one()
        assert latest["relative_strength_composite"] is None
