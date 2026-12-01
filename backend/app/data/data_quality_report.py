"""SQL-only data-foundation quality report for MySQL 8.0."""
from __future__ import annotations

import json
from sqlalchemy import text
from app.data.bhavcopy import make_engine


def build_report(engine, series: str = "EQ", jump_threshold: int = 40) -> dict:
    with engine.connect() as conn:
        overall = conn.execute(text("""
            SELECT MIN(trade_date) first_date, MAX(trade_date) last_date,
                   COUNT(DISTINCT trade_date) trading_dates,
                   COUNT(DISTINCT symbol) unique_symbols, COUNT(*) total_bars
            FROM daily_ohlcv WHERE series=:series
        """), {"series": series}).mappings().one()
        invalid = conn.execute(text("""
            SELECT COUNT(*) FROM daily_ohlcv
            WHERE series=:series AND (
              open<=0 OR high<=0 OR low<=0 OR close<=0 OR volume<0 OR
              low>LEAST(open,close) OR high<GREATEST(open,close) OR low>high
            )
        """), {"series": series}).scalar_one()
        daily = conn.execute(text("""
            SELECT trade_date, COUNT(*) stock_count
            FROM daily_ohlcv WHERE series=:series
            GROUP BY trade_date ORDER BY trade_date
        """), {"series": series}).mappings().all()
        monthly = conn.execute(text("""
            SELECT DATE_FORMAT(trade_date,'%Y-%m') month,
                   COUNT(DISTINCT trade_date) trading_days,
                   COUNT(DISTINCT symbol) unique_symbols, COUNT(*) total_bars
            FROM daily_ohlcv WHERE series=:series
            GROUP BY DATE_FORMAT(trade_date,'%Y-%m') ORDER BY month
        """), {"series": series}).mappings().all()
        mapped = conn.execute(text("""
            SELECT COUNT(*) FROM daily_ohlcv b JOIN daily_ohlcv_listing_map m
              ON m.trade_date=b.trade_date AND m.symbol=b.symbol AND m.series=b.series
            WHERE b.series=:series
        """), {"series": series}).scalar_one()
        calendar = conn.execute(text("""
            SELECT COUNT(*) FROM trading_calendar
            WHERE exchange_code='NSE' AND session_status IN ('OPEN','SPECIAL')
        """)).scalar_one()
        status = conn.execute(text("""
            SELECT status, COUNT(*) count FROM security_master_import_runs
            GROUP BY status
        """)).mappings().all()

    jumps = []
    previous = None
    for row in daily:
        current = int(row["stock_count"])
        if previous is not None and abs(current - previous["stock_count"]) >= jump_threshold:
            jumps.append({"trade_date": str(row["trade_date"]),
                          "previous_count": previous["stock_count"],
                          "stock_count": current,
                          "difference": current - previous["stock_count"]})
        previous = {"trade_date": row["trade_date"], "stock_count": current}

    total = int(overall["total_bars"] or 0)
    mapped = int(mapped or 0)
    return {
        "series": series,
        "overall": {k: (str(v) if k in {"first_date", "last_date"} and v else int(v or 0))
                    for k, v in overall.items()},
        "quality": {"invalid_ohlcv_rows": int(invalid), "mapped_bars": mapped,
                    "unmapped_bars": max(total - mapped, 0),
                    "listing_mapping_coverage_pct": round(mapped * 100 / total, 2) if total else 0.0,
                    "nse_calendar_open_sessions_loaded": int(calendar or 0)},
        "daily_count_jumps": jumps,
        "monthly_coverage": [dict(row) for row in monthly],
        "security_master_import_runs_by_status": [dict(row) for row in status],
        "notes": [
            "Calendar completeness cannot be certified until official NSE holiday/session data is imported.",
            "A missing security bar is not automatically a delisting; surveillance and per-security trading schedules must be considered.",
            "Technical indicators and strategies read daily_ohlcv directly by symbol and series; listing-map coverage is diagnostic only and does not gate analysis.",
            "This report reads SQL only and never downloads exchange files.",
        ],
    }


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Build SQL-only market-data quality report")
    parser.add_argument("--series", default="EQ")
    parser.add_argument("--jump-threshold", type=int, default=40)
    args = parser.parse_args()
    print(json.dumps(build_report(make_engine(), args.series.upper(), args.jump_threshold), indent=2, default=str))


if __name__ == "__main__":
    main()
