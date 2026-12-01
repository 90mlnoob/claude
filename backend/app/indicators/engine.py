"""SQL-only technical-indicator calculation and persistence pipeline."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from itertools import groupby
from typing import Any
import logging
import time

from sqlalchemy import (
    BigInteger, Column, Date, DateTime, Index, Integer, MetaData, Numeric,
    String, Table, Text, and_, bindparam, delete, insert, select, text, update,
)
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.data.bhavcopy import daily_ohlcv
from app.indicators.calculations import calculate_symbol_indicators

logger = logging.getLogger(__name__)

metadata = MetaData()

index_ohlcv = Table(
    "index_ohlcv", metadata,
    Column("trade_date", Date, primary_key=True),
    Column("index_code", String(32), primary_key=True),
    Column("open", Numeric(18, 4), nullable=False),
    Column("high", Numeric(18, 4), nullable=False),
    Column("low", Numeric(18, 4), nullable=False),
    Column("close", Numeric(18, 4), nullable=False),
    Column("volume", BigInteger),
    Column("turnover_inr", Numeric(22, 4)),
    Column("source_name", String(100)),
    Column("source_sha256", String(64)),
    Column("recorded_at", DateTime, nullable=False),
)

indicator_runs = Table(
    "technical_indicator_runs", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("started_at", DateTime, nullable=False),
    Column("finished_at", DateTime),
    Column("start_date", Date),
    Column("end_date", Date, nullable=False),
    Column("series", String(8), nullable=False),
    Column("price_basis", String(24), nullable=False),
    Column("benchmark_code", String(32)),
    Column("status", String(32), nullable=False),
    Column("symbols_processed", Integer, nullable=False, default=0),
    Column("rows_read", BigInteger, nullable=False, default=0),
    Column("rows_written", BigInteger, nullable=False, default=0),
    Column("benchmark_rows", Integer, nullable=False, default=0),
    Column("warning_summary", Text),
    Column("error_summary", Text),
)

indicator_snapshots = Table(
    "technical_indicator_snapshots", metadata,
    Column("trade_date", Date, primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("series", String(8), primary_key=True),
    Column("price_basis", String(24), nullable=False),
    Column("close", Numeric(18, 4), nullable=False),
    Column("sma_20", Numeric(20, 8)),
    Column("sma_50", Numeric(20, 8)),
    Column("sma_100", Numeric(20, 8)),
    Column("sma_150", Numeric(20, 8)),
    Column("sma_200", Numeric(20, 8)),
    Column("weekly_sma_30", Numeric(20, 8)),
    Column("weekly_sma_30_slope_4w_pct", Numeric(16, 8)),
    Column("rsi_14", Numeric(12, 8)),
    Column("macd_line", Numeric(20, 8)),
    Column("macd_signal", Numeric(20, 8)),
    Column("macd_histogram", Numeric(20, 8)),
    Column("atr_14", Numeric(20, 8)),
    Column("atr_14_pct", Numeric(16, 8)),
    Column("high_52w", Numeric(20, 8)),
    Column("low_52w", Numeric(20, 8)),
    Column("pct_from_52w_high", Numeric(16, 8)),
    Column("pct_above_52w_low", Numeric(16, 8)),
    Column("avg_volume_20", Numeric(24, 4)),
    Column("volume_ratio_20", Numeric(16, 8)),
    Column("relative_strength_63", Numeric(16, 8)),
    Column("relative_strength_126", Numeric(16, 8)),
    Column("relative_strength_252", Numeric(16, 8)),
    Column("relative_strength_composite", Numeric(16, 8)),
    Column("rs_percentile", Numeric(12, 8)),
    Column("history_bars", Integer, nullable=False),
    Column("weekly_history_bars", Integer, nullable=False),
    Column("benchmark_code", String(32)),
    Column("calculation_version", String(32), nullable=False),
    Column("calculated_at", DateTime, nullable=False),
    Index("ix_indicator_symbol_date", "symbol", "series", "trade_date"),
    Index("ix_indicator_date_rs", "trade_date", "rs_percentile"),
)

_NUMERIC_FIELDS = {
    "close", "sma_20", "sma_50", "sma_100", "sma_150", "sma_200",
    "weekly_sma_30", "weekly_sma_30_slope_4w_pct", "rsi_14", "macd_line",
    "macd_signal", "macd_histogram", "atr_14", "atr_14_pct", "high_52w",
    "low_52w", "pct_from_52w_high", "pct_above_52w_low", "avg_volume_20",
    "volume_ratio_20", "relative_strength_63", "relative_strength_126",
    "relative_strength_252", "relative_strength_composite", "rs_percentile",
}


def _decimalize(row: dict[str, Any]) -> dict[str, Any]:
    converted = dict(row)
    for field in _NUMERIC_FIELDS:
        value = converted.get(field)
        if value is not None:
            converted[field] = Decimal(str(round(float(value), 8)))
    return converted


def _upsert_rows(conn, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    dialect = conn.dialect.name
    if dialect == "mysql":
        # Use DBAPI executemany instead of generating one enormous multi-VALUES
        # SQL string. This reduces SQL parsing/packet overhead for large runs.
        stmt = mysql_insert(indicator_snapshots)
        updates = {
            column.name: getattr(stmt.inserted, column.name)
            for column in indicator_snapshots.columns
            if column.name not in {"trade_date", "symbol", "series"}
        }
        conn.execute(stmt.on_duplicate_key_update(**updates), rows)
    elif dialect == "sqlite":
        stmt = sqlite_insert(indicator_snapshots)
        updates = {
            column.name: getattr(stmt.excluded, column.name)
            for column in indicator_snapshots.columns
            if column.name not in {"trade_date", "symbol", "series"}
        }
        conn.execute(stmt.on_conflict_do_update(
            index_elements=["trade_date", "symbol", "series"], set_=updates
        ), rows)
    else:
        for row in rows:
            conn.execute(delete(indicator_snapshots).where(and_(
                indicator_snapshots.c.trade_date == row["trade_date"],
                indicator_snapshots.c.symbol == row["symbol"],
                indicator_snapshots.c.series == row["series"],
            )))
            conn.execute(insert(indicator_snapshots).values(**row))


def _as_date(value: date | str | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(value)


def compute_and_store(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    series: str = "EQ",
    benchmark_code: str = "NIFTY_500",
    price_basis: str = "RAW",
    batch_size: int = 1000,
) -> dict[str, Any]:
    """Recompute a date range from SQL, including earlier history for warm-up.

    Only RAW prices are enabled until corporate-action adjustment factors have
    been independently validated. The database remains the only data source.
    """
    start, end = _as_date(start), _as_date(end) or date.today()
    if start and start > end:
        raise ValueError("start date must be on or before end date")
    if price_basis.upper() != "RAW":
        raise ValueError("Only RAW price_basis is enabled; adjusted prices await validated corporate actions")
    series = series.upper()
    benchmark_code = benchmark_code.upper() if benchmark_code else None
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    with engine.begin() as conn:
        run_result = conn.execute(insert(indicator_runs).values(
            started_at=now, end_date=end, start_date=start, series=series,
            price_basis=price_basis.upper(), benchmark_code=benchmark_code,
            status="RUNNING", symbols_processed=0, rows_read=0, rows_written=0,
            benchmark_rows=0,
        ))
        run_id = run_result.inserted_primary_key[0]

    started_clock = time.monotonic()
    logger.info("Indicator run %s started: series=%s, range=%s..%s, benchmark=%s, batch_size=%s", run_id, series, start or "FULL_HISTORY", end, benchmark_code, batch_size)
    try:
        rows_read = rows_written = symbols_processed = 0
        rs_rank_rows: list[tuple[date, str, str, float]] = []
        benchmark_rows: list[dict[str, Any]] = []
        warnings: list[str] = []
        with engine.begin() as conn:
            if benchmark_code:
                benchmark_rows = [dict(row) for row in conn.execute(
                    select(index_ohlcv).where(index_ohlcv.c.index_code == benchmark_code,
                                              index_ohlcv.c.trade_date <= end)
                    .order_by(index_ohlcv.c.trade_date)
                ).mappings().all()]
                logger.info("Indicator run %s: loaded %s benchmark rows for %s", run_id, len(benchmark_rows), benchmark_code)
                if not benchmark_rows:
                    warnings.append(
                        f"No {benchmark_code} history in index_ohlcv; relative-strength fields will be NULL"
                    )

            delete_stmt = delete(indicator_snapshots).where(
                indicator_snapshots.c.series == series,
                indicator_snapshots.c.trade_date <= end,
            )
            if start:
                delete_stmt = delete_stmt.where(indicator_snapshots.c.trade_date >= start)
            logger.info("Indicator run %s: clearing prior snapshots for requested output range", run_id)
            conn.execute(delete_stmt)
            logger.info("Indicator run %s: beginning streamed OHLCV read and per-symbol calculations", run_id)

            # Fetch only fields used by the indicator calculations. The existing
            # ix_daily_ohlcv_symbol_date index is (symbol, trade_date DESC), so
            # this ordering avoids an unnecessary full filesort on MySQL.
            # calculate_symbol_indicators normalizes each symbol to ascending dates.
            bars_stmt = select(
                daily_ohlcv.c.trade_date, daily_ohlcv.c.symbol,
                daily_ohlcv.c.series, daily_ohlcv.c.open, daily_ohlcv.c.high,
                daily_ohlcv.c.low, daily_ohlcv.c.close, daily_ohlcv.c.volume,
            ).where(
                daily_ohlcv.c.series == series,
                daily_ohlcv.c.trade_date <= end,
            ).order_by(daily_ohlcv.c.symbol, daily_ohlcv.c.trade_date.desc())
            # MySQL server-side cursors cannot safely share a connection with
            # writes while the result is being streamed. Use a second read-only
            # connection there; SQLite tests use the transaction connection.
            separate_reader = engine.dialect.name == "mysql"
            read_conn = (
                engine.connect().execution_options(
                    stream_results=True, yield_per=max(batch_size, 1000)
                )
                if separate_reader else conn
            )
            try:
                result = read_conn.execute(bars_stmt)
                batch: list[dict[str, Any]] = []
                for _key, group in groupby(result.mappings(), key=lambda row: (row["symbol"], row["series"])):
                    symbol_bars = [dict(row) for row in group]
                    rows_read += len(symbol_bars)
                    symbol_indicators = calculate_symbol_indicators(
                        symbol_bars, benchmark_rows, benchmark_code=benchmark_code
                    )
                    symbols_processed += 1
                    if symbols_processed == 1 or symbols_processed % 25 == 0:
                        logger.info("Indicator run %s progress: symbols=%s, bars_read=%s, snapshots_written=%s, elapsed=%.1fs (current=%s)", run_id, symbols_processed, rows_read, rows_written, time.monotonic() - started_clock, _key[0])
                    for item in symbol_indicators:
                        if start and item["trade_date"] < start:
                            continue
                        item["calculated_at"] = now
                        batch.append(_decimalize(item))
                        if item.get("relative_strength_composite") is not None:
                            # Collect only keys and score for date-wise rank calculation.
                            rs_rank_rows.append((item["trade_date"], item["symbol"], item["series"],
                                                 float(item["relative_strength_composite"])))
                        if len(batch) >= batch_size:
                            _upsert_rows(conn, batch)
                            rows_written += len(batch)
                            logger.info("Indicator run %s write progress: snapshots_written=%s, symbols_processed=%s, bars_read=%s", run_id, rows_written, symbols_processed, rows_read)
                            batch.clear()
                    # Avoid retaining per-symbol full indicator rows after persistence.
                if batch:
                    _upsert_rows(conn, batch)
                    rows_written += len(batch)
                    logger.info("Indicator run %s final snapshot batch written: snapshots_written=%s", run_id, rows_written)
                    batch.clear()
            finally:
                if separate_reader:
                    read_conn.close()

            # Cross-sectional RS percentile is calculated only from the same date's
            # available, fully formed 63/126/252-session RS values.
            from collections import defaultdict
            scores_by_date: dict[date, list[tuple[str, str, float]]] = defaultdict(list)
            for trade_date, symbol, row_series, score in rs_rank_rows:
                scores_by_date[trade_date].append((symbol, row_series, score))
            logger.info("Indicator run %s: calculating cross-sectional RS percentiles for %s dates", run_id, len(scores_by_date))
            update_sql = text("""
                UPDATE technical_indicator_snapshots
                SET rs_percentile = :percentile
                WHERE trade_date = :trade_date AND symbol = :symbol AND series = :series
            """)
            percentile_updates: list[dict[str, Any]] = []
            for trade_date, scores in scores_by_date.items():
                if len(scores) < 2:
                    continue
                ordered = sorted(scores, key=lambda item: item[2])
                pos = 0
                while pos < len(ordered):
                    end_pos = pos + 1
                    while end_pos < len(ordered) and ordered[end_pos][2] == ordered[pos][2]:
                        end_pos += 1
                    avg_rank = ((pos + 1) + end_pos) / 2.0
                    pct = ((avg_rank - 1.0) / (len(ordered) - 1.0)) * 100.0
                    for symbol, row_series, _score in ordered[pos:end_pos]:
                        percentile_updates.append({
                            "trade_date": trade_date, "symbol": symbol,
                            "series": row_series, "percentile": round(pct, 8),
                        })
                    pos = end_pos
            for offset in range(0, len(percentile_updates), batch_size):
                conn.execute(update_sql, percentile_updates[offset:offset + batch_size])

            final_status = "COMPLETED_WITH_WARNINGS" if warnings else "COMPLETED"
            conn.execute(update(indicator_runs).where(indicator_runs.c.id == run_id).values(
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
                status=final_status, symbols_processed=symbols_processed,
                rows_read=rows_read, rows_written=rows_written,
                benchmark_rows=len(benchmark_rows),
                warning_summary="; ".join(warnings) if warnings else None,
            ))
        logger.info("Indicator run %s %s: symbols=%s, bars_read=%s, snapshots_written=%s, elapsed=%.1fs", run_id, final_status, symbols_processed, rows_read, rows_written, time.monotonic() - started_clock)
        return {
            "run_id": run_id, "status": final_status, "symbols_processed": symbols_processed,
            "rows_read": rows_read, "rows_written": rows_written,
            "benchmark_rows": len(benchmark_rows), "warnings": warnings,
        }
    except Exception as exc:
        logger.exception("Indicator run %s failed after %.1fs", run_id, time.monotonic() - started_clock)
        with engine.begin() as conn:
            conn.execute(update(indicator_runs).where(indicator_runs.c.id == run_id).values(
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
                status="FAILED", error_summary=str(exc)[:60000],
            ))
        raise

