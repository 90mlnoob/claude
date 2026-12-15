"""End-to-end daily NSE EOD refresh and technical recommendation pipeline.

Run from the backend directory:
    python -m app.run_daily

This runner performs incremental EQ bhavcopy ingestion, incremental NIFTY 50
benchmark synchronization, latest-session indicator/strategy calculations, and
strict post-run validation. It never triggers a full-history recalculation.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select

from app.data.bhavcopy import daily_ohlcv, latest_market_date, make_engine, run_range
from app.data.benchmark_data import index_ohlcv
from app.data.nse_sector_index_history import sync_nifty50_history, sync_sector_index_history
from app.data.nse_universe_sync import sync_nse_universe
from app.indicators.engine import indicator_snapshots
from app.screening.run import run_pipeline
from app.strategies.engine import strategy_signals

logger = logging.getLogger("app.run_daily")

EXPECTED_STRATEGIES = {
    "MINERVINI_TREND_TEMPLATE",
    "WEINSTEIN_STAGE_ANALYSIS",
    "TRADERLION_RS_LEADERSHIP",
    "VCP_BREAKOUT",
}


def _latest_and_count(engine, table, date_column, where_clause=None) -> tuple[date | None, int]:
    with engine.connect() as conn:
        query = select(func.max(date_column), func.count()).select_from(table)
        if where_clause is not None:
            query = query.where(where_clause)
        latest, count = conn.execute(query).one()
    return latest, int(count or 0)


def run_daily(*, batch_size: int = 250, end_date: date | None = None) -> dict[str, Any]:
    """Run the complete incremental pipeline and return an auditable report."""
    end_date = end_date or date.today()
    engine = make_engine()
    report: dict[str, Any] = {
        "started_for_date": end_date.isoformat(),
        "status": "RUNNING",
        "stages": {},
        "validation": {},
    }

    # 1. Incremental equity bhavcopy. A ten-calendar-day overlap retries
    # transient download gaps and is safe because persistence is idempotent.
    previous_eq_date = latest_market_date(engine)
    ingest_start = (
        max(date(2000, 1, 1), previous_eq_date - timedelta(days=10))
        if previous_eq_date else end_date - timedelta(days=430)
    )
    logger.info("Stage 1/5: ingesting EQ bhavcopy from %s through %s", ingest_start, end_date)
    ingestion = run_range(engine, ingest_start, end_date)
    report["stages"]["equity_bhavcopy"] = ingestion

    latest_eq, eq_rows = _latest_and_count(
        engine, daily_ohlcv, daily_ohlcv.c.trade_date,
        daily_ohlcv.c.series == "EQ",
    )
    if latest_eq is None or eq_rows == 0:
        raise RuntimeError("No EQ OHLCV data is available after bhavcopy ingestion.")
    report["validation"]["equity_ohlcv"] = {
        "latest_date": latest_eq.isoformat(),
        "rows": eq_rows,
        "ingestion_status": ingestion["status"],
    }

    # 2. Incremental NIFTY 50 benchmark sync. If fewer than 252 sessions are
    # present, request a wider range to establish full RS lookback coverage.
    latest_benchmark, benchmark_rows = _latest_and_count(
        engine, index_ohlcv, index_ohlcv.c.trade_date,
        index_ohlcv.c.index_code == "NIFTY_50",
    )
    if benchmark_rows >= 252 and latest_benchmark is not None:
        benchmark_start = max(date(2000, 1, 1), latest_benchmark - timedelta(days=10))
    else:
        benchmark_start = latest_eq - timedelta(days=500)

    logger.info(
        "Stage 2/5: syncing NIFTY 50 from %s through latest EQ session %s",
        benchmark_start, latest_eq,
    )
    benchmark_sync = sync_nifty50_history(
        from_date=benchmark_start,
        to_date=latest_eq,
        engine=engine,
    )
    report["stages"]["nifty50_sync"] = benchmark_sync

    latest_benchmark, benchmark_rows = _latest_and_count(
        engine, index_ohlcv, index_ohlcv.c.trade_date,
        index_ohlcv.c.index_code == "NIFTY_50",
    )
    if benchmark_rows < 252:
        raise RuntimeError(
            f"NIFTY_50 has only {benchmark_rows} sessions; at least 252 are required "
            "for complete 63/126/252-session relative-strength calculations."
        )
    if latest_benchmark is None or latest_benchmark < latest_eq:
        raise RuntimeError(
            f"NIFTY_50 is still behind EQ data (benchmark={latest_benchmark}, EQ={latest_eq}). "
            "No screening calculations were started."
        )
    report["validation"]["nifty50"] = {
        "latest_date": latest_benchmark.isoformat(),
        "sessions": benchmark_rows,
        "covers_latest_eq_date": latest_benchmark >= latest_eq,
    }


    # 3. Refresh NSE sector constituents and sector-index OHLC history.
    # This enrichment is non-blocking so NSE sector endpoint failures do not
    # prevent the core EQ/benchmark screening pipeline from completing.
    sector_sync_report: dict[str, Any] = {"status": "NOT_RUN"}
    try:
        logger.info("Stage 3/7: syncing NSE sector and broad-market constituent snapshots")
        sector_sync_report["constituents"] = sync_nse_universe(
            categories=["SectoralIndices", "BroadMarketIndices"], engine=engine,
            snapshot_date=latest_eq
        )
    except Exception as exc:
        logger.warning("NSE constituent sync failed; continuing core pipeline: %s", exc)
        sector_sync_report["constituents"] = {"status": "FAILED", "error": str(exc)[:1000]}

    try:
        with engine.connect() as conn:
            latest_sector = conn.execute(
                select(func.max(index_ohlcv.c.trade_date)).where(
                    index_ohlcv.c.index_code.like("NIFTY_%"),
                    index_ohlcv.c.index_code != "NIFTY_50",
                )
            ).scalar_one_or_none()
        sector_start = (
            max(date(2000, 1, 1), latest_sector - timedelta(days=10))
            if latest_sector else latest_eq - timedelta(days=500)
        )
        logger.info("Stage 3/7: syncing NSE sector-index history from %s", sector_start)
        sector_sync_report["index_history"] = sync_sector_index_history(
            from_date=sector_start, to_date=latest_eq, engine=engine
        )
    except Exception as exc:
        logger.warning("Sector index history sync failed; continuing core pipeline: %s", exc)
        sector_sync_report["index_history"] = {"status": "FAILED", "error": str(exc)[:1000]}

    constituent_status = sector_sync_report["constituents"].get("status", "SUCCEEDED")
    history_errors = sector_sync_report["index_history"].get("indices_failed", 0)
    sector_sync_report["status"] = (
        "SUCCEEDED" if constituent_status == "SUCCEEDED" and history_errors == 0
        else "PARTIAL"
    )
    report["stages"]["sector_data_sync"] = sector_sync_report

    # 4. Calculate only the latest EQ session. The indicator engine still reads
    # historical bars for warm-up, but persists only this requested output date.
    logger.info("Stage 3/5: calculating latest-session indicators for %s", latest_eq)
    pipeline = run_pipeline(
        start=latest_eq,
        end=latest_eq,
        series="EQ",
        benchmark="NIFTY_50",
        batch_size=batch_size,
    )
    report["stages"]["screening_pipeline"] = pipeline

    # 5. Verify exact-date indicator and signal coverage, not just MAX(date).
    logger.info("Stage 4/5: validating indicator and strategy outputs for %s", latest_eq)
    with engine.connect() as conn:
        indicator_count = conn.execute(
            select(func.count()).select_from(indicator_snapshots).where(
                indicator_snapshots.c.trade_date == latest_eq,
                indicator_snapshots.c.series == "EQ",
            )
        ).scalar_one()

        strategy_counts = dict(conn.execute(
            select(strategy_signals.c.strategy_code, func.count())
            .where(
                strategy_signals.c.signal_date == latest_eq,
                strategy_signals.c.series == "EQ",
            )
            .group_by(strategy_signals.c.strategy_code)
        ).all())

    missing_strategies = sorted(
        code for code in EXPECTED_STRATEGIES if int(strategy_counts.get(code, 0)) == 0
    )
    report["validation"]["analysis_outputs"] = {
        "signal_date": latest_eq.isoformat(),
        "indicator_snapshots": int(indicator_count or 0),
        "strategy_signal_counts": {k: int(v) for k, v in strategy_counts.items()},
        "missing_strategies": missing_strategies,
    }

    if int(indicator_count or 0) == 0:
        raise RuntimeError(f"No indicator snapshots were written for {latest_eq}.")
    if missing_strategies:
        raise RuntimeError(
            "No strategy signals were persisted for: " + ", ".join(missing_strategies)
        )
    if not pipeline.get("ready"):
        raise RuntimeError(
            "Screening pipeline did not report READY. See stages.screening_pipeline "
            "and validation details in this report."
        )

    # 6. Final freshness gate.
    final_eq, _ = _latest_and_count(
        engine, daily_ohlcv, daily_ohlcv.c.trade_date,
        daily_ohlcv.c.series == "EQ",
    )
    final_indicators, _ = _latest_and_count(
        engine, indicator_snapshots, indicator_snapshots.c.trade_date,
        indicator_snapshots.c.series == "EQ",
    )
    final_signals, _ = _latest_and_count(
        engine, strategy_signals, strategy_signals.c.signal_date,
        strategy_signals.c.series == "EQ",
    )
    freshness_ok = final_eq == latest_eq and final_indicators == latest_eq and final_signals == latest_eq
    report["validation"]["freshness"] = {
        "latest_eq_date": final_eq.isoformat() if final_eq else None,
        "latest_indicator_date": final_indicators.isoformat() if final_indicators else None,
        "latest_signal_date": final_signals.isoformat() if final_signals else None,
        "all_current": freshness_ok,
    }
    if not freshness_ok:
        raise RuntimeError("Final freshness validation failed; output dates do not match.")

    report["status"] = "READY"
    report["recommendation_scope"] = (
        "Technical recommendations from Minervini, Weinstein, TraderLion RS and VCP. "
        "Fundamental/CAN SLIM and sector-rotation components still depend on their "
        "separate source-data imports."
    )
    logger.info("Stage 5/5: daily refresh READY for %s", latest_eq)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ingest NSE EOD data, sync NIFTY 50, calculate indicators/strategies, and validate."
    )
    parser.add_argument("--batch-size", type=int, default=250)
    parser.add_argument("--serve", action="store_true", help="Start the local dashboard after a successful refresh")
    parser.add_argument("--end-date", type=date.fromisoformat, default=date.today(),
                        help="Ingestion upper bound YYYY-MM-DD (defaults to today)")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True,
    )
    try:
        result = run_daily(batch_size=args.batch_size, end_date=args.end_date)
        print(json.dumps(result, indent=2, default=str))
        print("\nDAILY PIPELINE: READY")
        if args.serve:
            import uvicorn
            logger.info("Starting dashboard at http://127.0.0.1:8000/dashboard/")
            uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
    except Exception as exc:
        logger.exception("Daily pipeline failed: %s", exc)
        print(json.dumps({"status": "FAILED", "error": str(exc)}, indent=2))
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
