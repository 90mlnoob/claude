"""Point-in-time strategy evaluation and SQL persistence."""
from __future__ import annotations

from datetime import date, datetime, timezone
from itertools import groupby
from typing import Any, Iterable
import logging
import time

from sqlalchemy import (
    BigInteger, Column, Date, DateTime, ForeignKey, Index, Integer, JSON, MetaData, Numeric,
    String, Table, Text, and_, delete, insert, select, update,
)
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.indicators.engine import indicator_snapshots
from app.data.bhavcopy import daily_ohlcv
from app.strategies.config import load_strategy_config
from app.strategies.minervini.template import evaluate_minervini
from app.strategies.weinstein.stages import classify_weinstein_stage
from app.strategies.traderlion.relative_strength import evaluate_rs_leadership
from app.strategies.vcp.pattern import evaluate_vcp

logger = logging.getLogger(__name__)

metadata = MetaData()

strategy_runs = Table(
    "strategy_runs", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("strategy_code", String(48), nullable=False),
    Column("start_date", Date),
    Column("end_date", Date, nullable=False),
    Column("series", String(8), nullable=False),
    Column("started_at", DateTime, nullable=False),
    Column("finished_at", DateTime),
    Column("status", String(32), nullable=False),
    Column("rows_evaluated", BigInteger, nullable=False, default=0),
    Column("pass_count", BigInteger, nullable=False, default=0),
    Column("fail_count", BigInteger, nullable=False, default=0),
    Column("not_evaluable_count", BigInteger, nullable=False, default=0),
    Column("status_counts", JSON),
    Column("calculation_version", String(32), nullable=False),
    Column("error_summary", Text),
    Index("ix_strategy_runs_code_date", "strategy_code", "end_date"),
)

strategy_signals = Table(
    "strategy_signals", metadata,
    Column("signal_date", Date, primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("series", String(8), primary_key=True),
    Column("strategy_code", String(48), primary_key=True),
    Column("run_id", BigInteger, ForeignKey("strategy_runs.id"), nullable=False),
    Column("status", String(32), nullable=False),
    Column("stage", String(24)),
    Column("score", Numeric(8, 3)),
    Column("conditions_json", JSON, nullable=False),
    Column("explanation", Text, nullable=False),
    Column("calculation_version", String(32), nullable=False),
    Column("calculated_at", DateTime, nullable=False),
    Index("ix_strategy_signals_lookup", "strategy_code", "signal_date", "series", "status"),
)

STRATEGIES = {
    "MINERVINI": {
        "code": "MINERVINI_TREND_TEMPLATE",
        "version": "1.0.0",
    },
    "WEINSTEIN": {
        "code": "WEINSTEIN_STAGE_ANALYSIS",
        "version": "1.0.0",
    },
    "TRADERLION_RS": {
        "code": "TRADERLION_RS_LEADERSHIP",
        "version": "1.0.0",
    },
    "VCP": {
        "code": "VCP_BREAKOUT",
        "version": "1.0.0",
    },
}


def _as_date(value: date | str | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    return date.fromisoformat(value)


def _float_or_none(value: Any) -> float | None:
    return None if value is None else float(value)


def _upsert_signals(conn, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    dialect = conn.dialect.name
    if dialect == "mysql":
        stmt = mysql_insert(strategy_signals).values(rows)
        updates = {
            column.name: getattr(stmt.inserted, column.name)
            for column in strategy_signals.columns
            if column.name not in {"signal_date", "symbol", "series", "strategy_code"}
        }
        conn.execute(stmt.on_duplicate_key_update(**updates))
    elif dialect == "sqlite":
        stmt = sqlite_insert(strategy_signals).values(rows)
        updates = {
            column.name: getattr(stmt.excluded, column.name)
            for column in strategy_signals.columns
            if column.name not in {"signal_date", "symbol", "series", "strategy_code"}
        }
        conn.execute(stmt.on_conflict_do_update(
            index_elements=["signal_date", "symbol", "series", "strategy_code"],
            set_=updates,
        ))
    else:
        for row in rows:
            conn.execute(delete(strategy_signals).where(and_(
                strategy_signals.c.signal_date == row["signal_date"],
                strategy_signals.c.symbol == row["symbol"],
                strategy_signals.c.series == row["series"],
                strategy_signals.c.strategy_code == row["strategy_code"],
            )))
            conn.execute(insert(strategy_signals).values(**row))


def compute_strategies(
    engine: Engine,
    *,
    start: date | None = None,
    end: date | None = None,
    series: str = "EQ",
    strategies: Iterable[str] = ("MINERVINI", "WEINSTEIN", "TRADERLION_RS", "VCP"),
    batch_size: int = 1000,
) -> dict[str, Any]:
    """Evaluate deterministic strategies from SQL snapshots and raw daily bars.

    VCP reads raw daily OHLCV in a second streaming cursor. Every calculation is
    trailing-only; pivot/breakout checks exclude the current bar from the pivot.
    Only dates in [start, end] are written.
    """
    start, end = _as_date(start), _as_date(end) or date.today()
    if start and start > end:
        raise ValueError("start date must be on or before end date")
    series = series.upper()
    selected = [str(item).upper() for item in strategies]
    if not selected or any(item not in STRATEGIES for item in selected):
        raise ValueError(f"strategies must be selected from {sorted(STRATEGIES)}")
    if batch_size < 1:
        raise ValueError("batch_size must be positive")

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    started_clock = time.monotonic()
    logger.info("Strategy run starting: series=%s, range=%s..%s, strategies=%s, batch_size=%s", series, start or "FULL_HISTORY", end, ",".join(selected), batch_size)
    run_ids: dict[str, int] = {}
    for strategy_name in selected:
        definition = STRATEGIES[strategy_name]
        with engine.begin() as conn:
            result = conn.execute(insert(strategy_runs).values(
                strategy_code=definition["code"], start_date=start, end_date=end,
                series=series, started_at=now, status="RUNNING", rows_evaluated=0,
                pass_count=0, fail_count=0, not_evaluable_count=0,
                calculation_version=definition["version"],
            ))
            run_ids[strategy_name] = result.inserted_primary_key[0]

    strategy_config = load_strategy_config()
    minervini_config = strategy_config.get("minervini", {})
    weinstein_config = strategy_config.get("weinstein", {})
    rs_config = strategy_config.get("relative_strength", {})
    vcp_config = strategy_config.get("vcp", {})
    vcp_window = int(vcp_config.get("contraction_window_sessions", 10))
    vcp_max_contractions = int(vcp_config.get("max_contractions", 4))
    vcp_history_bars = max(61, (vcp_max_contractions + 2) * vcp_window + 1)
    sma200_lookback = int(minervini_config.get("long_ma_slope_lookback_days", 20))
    summaries: dict[str, dict[str, Any]] = {
        name: {"run_id": run_ids[name], "rows_evaluated": 0, "pass_count": 0,
               "fail_count": 0, "not_evaluable_count": 0, "status_counts": {}}
        for name in selected
    }
    try:
        stmt = select(indicator_snapshots).where(
            indicator_snapshots.c.series == series,
            indicator_snapshots.c.trade_date <= end,
        ).order_by(indicator_snapshots.c.symbol, indicator_snapshots.c.trade_date)

        # MySQL server-side read cursors should not share their connection with
        # writes. SQLite tests can use a separate connection too for consistency.
        read_conn = engine.connect().execution_options(stream_results=True)
        bar_read_conn = (engine.connect().execution_options(stream_results=True)
                         if "VCP" in selected else None)
        result = None
        bar_result = None
        try:
            logger.info("Strategy evaluation: streaming technical-indicator history%s", " and raw OHLCV for VCP" if bar_read_conn is not None else "")
            result = read_conn.execute(stmt)
            bar_result = None
            bar_groups = None
            current_bar_group = None
            if bar_read_conn is not None:
                bar_stmt = select(daily_ohlcv).where(
                    daily_ohlcv.c.series == series,
                    daily_ohlcv.c.trade_date <= end,
                ).order_by(daily_ohlcv.c.symbol, daily_ohlcv.c.trade_date)
                bar_result = bar_read_conn.execute(bar_stmt)
                bar_groups = iter(groupby(bar_result.mappings(), key=lambda row: row["symbol"]))
                current_bar_group = next(bar_groups, None)
            batch: list[dict[str, Any]] = []
            symbols_processed = 0
            rows_flushed = 0
            for (symbol, row_series), grouped in groupby(
                    result.mappings(), key=lambda row: (row["symbol"], row["series"])
                ):
                    history = [dict(row) for row in grouped]
                    symbols_processed += 1
                    if symbols_processed == 1 or symbols_processed % 25 == 0:
                        evaluated = sum(item["rows_evaluated"] for item in summaries.values())
                        logger.info("Strategy progress: symbols=%s, evaluations=%s, pending_signals=%s, flushed_signals=%s, elapsed=%.1fs (current=%s)", symbols_processed, evaluated, len(batch), rows_flushed, time.monotonic() - started_clock, symbol)
                    symbol_bars: list[dict[str, Any]] = []
                    if bar_groups is not None:
                        while current_bar_group is not None and current_bar_group[0] < symbol:
                            current_bar_group = next(bar_groups, None)
                        if current_bar_group is not None and current_bar_group[0] == symbol:
                            symbol_bars = [dict(row) for row in current_bar_group[1]]
                            current_bar_group = next(bar_groups, None)
                    bar_index_by_date = {bar["trade_date"]: i for i, bar in enumerate(symbol_bars)}
                    prior_rs_index = max(0, 20)
                    for index, snapshot in enumerate(history):
                        trade_date = snapshot["trade_date"]
                        if start and trade_date < start:
                            continue
                        if trade_date > end:
                            continue
                        prior_sma200 = None
                        if index >= sma200_lookback:
                            prior_sma200 = _float_or_none(
                                history[index - sma200_lookback].get("sma_200")
                            )

                        evaluations: dict[str, dict[str, Any]] = {}
                        if "MINERVINI" in selected:
                            evaluations["MINERVINI"] = evaluate_minervini(
                                snapshot,
                                sma_200_20_sessions_ago=prior_sma200,
                                minimum_rs_percentile=float(minervini_config.get("minimum_rs_percentile", 70)),
                                minimum_pct_above_52w_low=float(minervini_config.get("minimum_gain_from_52w_low_pct", 25)),
                                maximum_pct_below_52w_high=float(minervini_config.get("maximum_distance_from_52w_high_pct", 25)),
                            )
                        if "WEINSTEIN" in selected:
                            evaluations["WEINSTEIN"] = classify_weinstein_stage(
                                snapshot,
                                rising_slope_pct=float(weinstein_config.get("stage_2_min_slope_4w_pct", 1.0)),
                                falling_slope_pct=float(weinstein_config.get("stage_4_max_slope_4w_pct", -1.0)),
                                near_ma_band_pct=float(weinstein_config.get("near_ma_band_pct", 3.0)),
                                weak_high_distance_pct=float(weinstein_config.get("stage_1_max_distance_from_52w_high_pct", -20.0)),
                                minimum_weekly_history_bars=int(weinstein_config.get("minimum_weekly_history_bars", 34)),
                            )

                        if "TRADERLION_RS" in selected:
                            prior_rs = None
                            if index >= 20:
                                prior_rs = _float_or_none(history[index - 20].get("rs_percentile"))
                            evaluations["TRADERLION_RS"] = evaluate_rs_leadership(
                                snapshot, prior_percentile=prior_rs,
                                minimum_percentile=float(rs_config.get("leadership_percentile", 80.0)),
                                require_positive_periods=bool(rs_config.get("require_positive_63_126_252", True)),
                            )
                        if "VCP" in selected:
                            bar_index = bar_index_by_date.get(trade_date)
                            bars_asof = symbol_bars[max(0, bar_index - vcp_history_bars + 1):bar_index + 1] if bar_index is not None else []
                            evaluations["VCP"] = evaluate_vcp(
                                bars_asof,
                                min_contractions=int(vcp_config.get("min_contractions", 2)),
                                max_contractions=vcp_max_contractions,
                                window=vcp_window,
                                max_setup_distance_pct=float(vcp_config.get("max_distance_below_pivot_pct", 5.0)),
                                dryup_ratio=float(vcp_config.get("volume_dryup_ratio", 0.70)),
                                breakout_volume_multiple=float(vcp_config.get("breakout_volume_multiple", 1.5)),
                            )

                        for strategy_name, evaluation in evaluations.items():
                            summary = summaries[strategy_name]
                            status = evaluation["status"]
                            summary["rows_evaluated"] += 1
                            summary["status_counts"][status] = summary["status_counts"].get(status, 0) + 1
                            if status in {"PASS", "STAGE_2", "SETUP", "BREAKOUT"}:
                                summary["pass_count"] += 1
                            elif status in {"FAIL", "STAGE_4", "NO_SETUP"}:
                                summary["fail_count"] += 1
                            elif status == "NOT_EVALUABLE":
                                summary["not_evaluable_count"] += 1

                            score = evaluation.get("score")
                            batch.append({
                                "signal_date": trade_date,
                                "symbol": symbol,
                                "series": row_series,
                                "strategy_code": evaluation["strategy_code"],
                                "run_id": run_ids[strategy_name],
                                "status": status,
                                "stage": evaluation.get("stage"),
                                "score": None if score is None else round(float(score), 3),
                                "conditions_json": evaluation.get("conditions", []),
                                "explanation": evaluation.get("summary", ""),
                                "calculation_version": evaluation["calculation_version"],
                                "calculated_at": now,
                            })
                            if len(batch) >= batch_size:
                                # Commit each bounded batch. A transaction spanning the
                                # complete multi-year evaluation exhausts InnoDB locks.
                                with engine.begin() as write_conn:
                                    _upsert_signals(write_conn, batch)
                                    for checkpoint_name in selected:
                                        checkpoint = summaries[checkpoint_name]
                                        conn_result = write_conn.execute(update(strategy_runs).where(
                                            strategy_runs.c.id == run_ids[checkpoint_name]
                                        ).values(
                                            rows_evaluated=checkpoint["rows_evaluated"],
                                            pass_count=checkpoint["pass_count"],
                                            fail_count=checkpoint["fail_count"],
                                            not_evaluable_count=checkpoint["not_evaluable_count"],
                                            status_counts=dict(checkpoint["status_counts"]),
                                        ))
                                rows_flushed += len(batch)
                                logger.info("Strategy write progress: signals_committed=%s, symbols_processed=%s", rows_flushed, symbols_processed)
                                batch.clear()
            if batch:
                with engine.begin() as write_conn:
                    _upsert_signals(write_conn, batch)
                    for checkpoint_name in selected:
                        checkpoint = summaries[checkpoint_name]
                        write_conn.execute(update(strategy_runs).where(
                            strategy_runs.c.id == run_ids[checkpoint_name]
                        ).values(
                            rows_evaluated=checkpoint["rows_evaluated"],
                            pass_count=checkpoint["pass_count"],
                            fail_count=checkpoint["fail_count"],
                            not_evaluable_count=checkpoint["not_evaluable_count"],
                            status_counts=dict(checkpoint["status_counts"]),
                        ))
                rows_flushed += len(batch)
                logger.info("Strategy final signal batch committed: signals_committed=%s", rows_flushed)
        finally:
            if result is not None:
                result.close()
            if bar_result is not None:
                bar_result.close()
            read_conn.close()
            if bar_read_conn is not None:
                bar_read_conn.close()

        final_results = {}
        for strategy_name in selected:
            summary = summaries[strategy_name]
            definition = STRATEGIES[strategy_name]
            final_status = "COMPLETED" if summary["rows_evaluated"] else "COMPLETED_EMPTY"
            with engine.begin() as conn:
                conn.execute(update(strategy_runs).where(
                    strategy_runs.c.id == run_ids[strategy_name]
                ).values(
                    finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    status=final_status,
                    rows_evaluated=summary["rows_evaluated"],
                    pass_count=summary["pass_count"],
                    fail_count=summary["fail_count"],
                    not_evaluable_count=summary["not_evaluable_count"],
                    status_counts=summary["status_counts"],
                ))
            final_results[strategy_name] = {**summary, "status": final_status,
                                            "strategy_code": definition["code"]}
        logger.info("Strategy runs completed: symbols=%s, signals_written=%s, elapsed=%.1fs", symbols_processed, rows_flushed, time.monotonic() - started_clock)
        return {"series": series, "start_date": start, "end_date": end,
                "results": final_results}
    except Exception as exc:
        logger.exception("Strategy evaluation failed after %.1fs", time.monotonic() - started_clock)
        for strategy_name in selected:
            with engine.begin() as conn:
                conn.execute(update(strategy_runs).where(
                    strategy_runs.c.id == run_ids[strategy_name]
                ).values(
                    finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    status="FAILED", error_summary=str(exc)[:60000],
                ))
        raise
