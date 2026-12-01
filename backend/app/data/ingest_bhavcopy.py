"""CLI: backfill 14 months or ingest a specific/latest trading date."""
from __future__ import annotations
import argparse
import calendar
from datetime import date, timedelta
from app.data.bhavcopy import make_engine, metadata, run_range


def subtract_months(value: date, months: int) -> date:
    month_index = value.year * 12 + value.month - 1 - months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest NSE cash-market bhavcopy into SQL")
    parser.add_argument("--backfill-months", type=int, default=0, help="Backfill this many calendar months")
    parser.add_argument("--start", type=date.fromisoformat, help="Start date YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, default=date.today(), help="End date YYYY-MM-DD")
    parser.add_argument("--date", type=date.fromisoformat, help="Ingest exactly one date YYYY-MM-DD")
    args = parser.parse_args()
    if args.date:
        start = end = args.date
    elif args.start:
        start, end = args.start, args.end
    elif args.backfill_months > 0:
        end, start = args.end, subtract_months(args.end, args.backfill_months)
    else:
        # Incremental run starts the day after the latest date already stored.
        from app.data.bhavcopy import latest_market_date
        engine = make_engine()
        metadata.create_all(engine)
        last = latest_market_date(engine)
        # Reprocess a 10-calendar-day overlap so transient download failures are retried.
        # Upserts/session replacement make this safe and idempotent.
        start = max(date(2000, 1, 1), last - timedelta(days=10)) if last else subtract_months(args.end, 14)
        end = args.end
    engine = make_engine()
    result = run_range(engine, start, end)
    print(result)
    if result["status"] == "completed_with_gaps":
        print("Some weekdays were unavailable (usually exchange holidays or unpublished files). Review ingestion_runs.error_summary.")

if __name__ == "__main__":
    main()
