"""One-command technical screening pipeline over already-ingested SQL data.

This command intentionally does not download market data. Run the incremental NSE
EOD ingestion command first, then this pipeline recalculates indicators and signals.
"""
from __future__ import annotations

import argparse
import logging
import json
import logging
import time
from datetime import date
from typing import Any

from sqlalchemy import inspect, select, func

from app.data.bhavcopy import make_engine, daily_ohlcv
from app.indicators.engine import index_ohlcv, indicator_snapshots, compute_and_store
from app.strategies.engine import strategy_signals, compute_strategies

logger = logging.getLogger(__name__)

REQUIRED_TABLES = {
    "daily_ohlcv", "index_ohlcv", "technical_indicator_runs",
    "technical_indicator_snapshots", "strategy_runs", "strategy_signals",
}


def _configured_benchmark(benchmark: str | None = None) -> str:
    if benchmark and benchmark.strip():
        return benchmark.strip().upper()
    from app.core.config import get_settings
    return get_settings().benchmark_index_code.strip().upper()


def inspect_screening_inputs(engine, series: str = "EQ", benchmark: str | None = None) -> dict[str, Any]:
    """Return a preflight report without mutating the database."""
    benchmark = _configured_benchmark(benchmark)
    existing = set(inspect(engine).get_table_names())
    missing = sorted(REQUIRED_TABLES - existing)
    if missing:
        return {"ready": False, "status": "MIGRATIONS_MISSING", "missing_tables": missing,
                "next_step": "Apply the missing SQL migrations before running the screening pipeline."}

    with engine.connect() as conn:
        latest_bar = conn.execute(select(func.max(daily_ohlcv.c.trade_date)).where(
            daily_ohlcv.c.series == series.upper())).scalar_one_or_none()
        bar_count = conn.execute(select(func.count()).select_from(daily_ohlcv).where(
            daily_ohlcv.c.series == series.upper())).scalar_one()
        latest_benchmark = conn.execute(select(func.max(index_ohlcv.c.trade_date)).where(
            index_ohlcv.c.index_code == benchmark.upper())).scalar_one_or_none()
        benchmark_count = conn.execute(select(func.count()).select_from(index_ohlcv).where(
            index_ohlcv.c.index_code == benchmark.upper())).scalar_one()
        latest_indicators = conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(
            indicator_snapshots.c.series == series.upper())).scalar_one_or_none()
        signal_dates = conn.execute(select(strategy_signals.c.strategy_code,
            func.max(strategy_signals.c.signal_date).label("latest_date")).where(
                strategy_signals.c.series == series.upper()).group_by(strategy_signals.c.strategy_code)).all()

    required_benchmark = benchmark_count >= 252
    indicators_current = latest_bar is not None and latest_indicators is not None and latest_indicators >= latest_bar
    latest_signal_map = {row.strategy_code: row.latest_date for row in signal_dates}
    expected = {"MINERVINI_TREND_TEMPLATE", "WEINSTEIN_STAGE_ANALYSIS",
                "TRADERLION_RS_LEADERSHIP", "VCP_BREAKOUT"}
    strategies_current = latest_bar is not None and all(latest_signal_map.get(code) == latest_bar for code in expected)
    technical_ready = latest_bar is not None and indicators_current and strategies_current
    warnings = []
    if not required_benchmark:
        warnings.append(f"{benchmark} has {benchmark_count} rows; 252 sessions are recommended for full 63/126/252 RS screening.")
    if not indicators_current:
        warnings.append("Technical indicators are missing or behind the latest EQ OHLCV date.")
    if not strategies_current:
        warnings.append("One or more strategy signal sets are missing or behind the latest EQ OHLCV date.")
    return {
        "ready": technical_ready,
        "status": ("READY" if technical_ready and required_benchmark else
                  "READY_WITH_LIMITATIONS" if technical_ready else "NEEDS_REFRESH_OR_DATA"),
        "series": series.upper(),
        "latest_ohlcv_date": latest_bar.isoformat() if latest_bar else None,
        "ohlcv_rows": int(bar_count),
        "benchmark": benchmark.upper(),
        "benchmark_rows": int(benchmark_count),
        "benchmark_latest_date": latest_benchmark.isoformat() if latest_benchmark else None,
        "benchmark_252_sessions_available": required_benchmark,
        "latest_indicator_date": latest_indicators.isoformat() if latest_indicators else None,
        "latest_strategy_dates": {k: v.isoformat() if v else None for k, v in latest_signal_map.items()},
        "warnings": warnings,
        "fundamentals_required_for_technical_screen": False,
        "sector_mapping_required_for_technical_screen": False,
    }


def run_pipeline(*, start: date | None = None, end: date | None = None,
                 series: str = "EQ", benchmark: str | None = None, batch_size: int = 1000) -> dict[str, Any]:
    benchmark = _configured_benchmark(benchmark)
    engine = make_engine()
    started = time.monotonic()
    logger.info("Screening pipeline started: series=%s, benchmark=%s, start=%s, end=%s", series, benchmark, start or "FULL_HISTORY", end or "LATEST")
    logger.info("Stage 1/4: checking database tables and input data readiness")
    preflight = inspect_screening_inputs(engine, series, benchmark)
    if preflight.get("status") == "MIGRATIONS_MISSING":
        return preflight

    latest_bar = date.fromisoformat(preflight["latest_ohlcv_date"]) if preflight.get("latest_ohlcv_date") else None
    if latest_bar is None:
        return {"ready": False, "status": "NO_EQ_MARKET_DATA", "next_step": "Import NSE EQ daily bhavcopy data first."}
    effective_end = end or latest_bar
    if effective_end > latest_bar:
        return {"ready": False, "status": "END_DATE_AFTER_MARKET_DATA", "latest_ohlcv_date": latest_bar.isoformat()}

    logger.info("Stage 2/4: computing technical indicators through %s", effective_end)
    indicator_result = compute_and_store(engine, start=start, end=effective_end,
        series=series, benchmark_code=benchmark, batch_size=batch_size)
    logger.info("Stage 3/4: evaluating Minervini, Weinstein, TraderLion RS and VCP")
    strategy_result = compute_strategies(engine, start=start, end=effective_end,
        series=series, strategies=("MINERVINI", "WEINSTEIN", "TRADERLION_RS", "VCP"), batch_size=batch_size)
    logger.info("Stage 4/4: validating output freshness and screening readiness")
    readiness = inspect_screening_inputs(engine, series, benchmark)
    logger.info("Screening pipeline finished: status=%s, ready=%s, elapsed=%.1fs", "COMPLETED" if readiness.get("ready") else "COMPLETED_WITH_WARNINGS", readiness.get("ready"), time.monotonic() - started)
    return {"ready": readiness.get("ready", False), "status": "COMPLETED" if readiness.get("ready") else "COMPLETED_WITH_WARNINGS",
            "preflight_before_run": preflight, "indicators": indicator_result,
            "strategies": strategy_result, "readiness_after_run": readiness,
            "next_step": "Start the API and open /dashboard/, then review GET /api/v1/screener."}


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh indicators and all four strategy screens from SQL EOD data")
    parser.add_argument("--start", type=date.fromisoformat, help="Optional first date to rebuild; prior history is used for warm-up")
    parser.add_argument("--end", type=date.fromisoformat, help="Optional end date; defaults to latest stored EQ session")
    parser.add_argument("--series", default="EQ")
    parser.add_argument("--benchmark", default=None, help="Imported index code; defaults to IMI_BENCHMARK_INDEX (NIFTY_50 by default)")
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S", force=True)
    result = run_pipeline(start=args.start, end=args.end, series=args.series,
                          benchmark=args.benchmark, batch_size=args.batch_size)
    print(json.dumps(result, indent=2, default=str))
    if not result.get("ready") and result.get("status") not in {"COMPLETED_WITH_WARNINGS"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
