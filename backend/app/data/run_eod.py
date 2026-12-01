"""Automated incremental NSE EOD ingestion and screening orchestrator.

Requires existing historical EQ data and an authorized/available NSE data connection.
Does not run security-master imports, schema migrations, or historical OHLCV backfills.
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import date, timedelta

from sqlalchemy import select, func

from app.data.bhavcopy import make_engine, daily_ohlcv, run_range
from app.data.nse_sector_index_history import sync_sector_index_history, sync_nifty50_history
from app.screening.run import run_pipeline

logger = logging.getLogger(__name__)


def run_eod(*, end: date | None = None, include_sectors: bool = True) -> dict:
    engine = make_engine()
    end = end or date.today()
    with engine.connect() as conn:
        latest = conn.execute(
            select(func.max(daily_ohlcv.c.trade_date)).where(daily_ohlcv.c.series == "EQ")
        ).scalar_one_or_none()
    if latest is None:
        raise RuntimeError(
            "No existing EQ history found. Run the approved initial historical import manually first; "
            "the scheduler deliberately does not launch a large backfill."
        )

    # Re-fetch a short overlap to recover missed/re-published sessions idempotently.
    import_start = max(date(2000, 1, 1), latest - timedelta(days=10))
    logger.info("EOD EQ import: %s through %s", import_start, end)
    eq_result = run_range(engine, import_start, end)
    with engine.connect() as conn:
        latest_after = conn.execute(
            select(func.max(daily_ohlcv.c.trade_date)).where(daily_ohlcv.c.series == "EQ")
        ).scalar_one_or_none()
    if latest_after is None:
        raise RuntimeError("EQ import completed without any available market date")

    # Keep broad-market benchmark and sector index history aligned to the latest
    # available EQ session. Existing history is retained; only an overlap is fetched.
    index_start = max(date(2000, 1, 1), latest_after - timedelta(days=10))
    benchmark_result = sync_nifty50_history(
        from_date=index_start, to_date=latest_after, engine=engine
    )
    sector_result = None
    if include_sectors:
        sector_result = sync_sector_index_history(
            from_date=index_start, to_date=latest_after, engine=engine
        )

    # Daily run writes only the latest signal date; the indicator/strategy readers
    # still use earlier history for warm-up and the 20-session RS trend comparison.
    screening_result = run_pipeline(
        start=latest_after, end=latest_after, series="EQ", benchmark="NIFTY_50"
    )
    return {
        "trade_date": latest_after.isoformat(),
        "eq_import": eq_result,
        "benchmark_import": benchmark_result,
        "sector_import": sector_result,
        "screening": screening_result,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Incremental NSE EOD import + NIFTY 50/sector sync + screening")
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    parser.add_argument("--skip-sectors", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True,
    )
    result = run_eod(end=args.end, include_sectors=not args.skip_sectors)
    print(json.dumps(result, indent=2, default=str))
    if result.get("screening", {}).get("status") not in {"COMPLETED", "COMPLETED_WITH_WARNINGS"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
