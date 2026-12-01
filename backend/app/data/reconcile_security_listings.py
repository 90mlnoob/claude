"""Conservatively map existing daily OHLCV bars to effective-dated listings."""
from __future__ import annotations

import json
from sqlalchemy import text
from app.data.bhavcopy import make_engine


def reconcile(engine) -> dict[str, int]:
    """Insert missing mappings; never overwrite an existing mapping or OHLCV row.

    Exact ISIN+symbol+series+validity matches are preferred. Rows without an
    ISIN are mapped only when exactly one listing matches symbol/series/date.
    """
    with engine.begin() as conn:
        exact = conn.execute(text("""
            INSERT IGNORE INTO daily_ohlcv_listing_map
                (trade_date,symbol,series,listing_id,mapping_method,mapping_confidence)
            SELECT b.trade_date,b.symbol,b.series,l.listing_id,'EXACT_ISIN',0.9900
            FROM daily_ohlcv b
            JOIN security_listings l
              ON l.exchange_code='NSE' AND l.segment_code='CM'
             AND l.symbol=b.symbol AND l.series=b.series AND l.isin=b.isin
             AND b.trade_date>=l.valid_from
             AND (l.valid_to IS NULL OR b.trade_date<=l.valid_to)
            WHERE b.isin IS NOT NULL AND b.isin<>''
        """))
        exact_inserted = max(int(exact.rowcount or 0), 0)

        conservative = conn.execute(text("""
            INSERT IGNORE INTO daily_ohlcv_listing_map
                (trade_date,symbol,series,listing_id,mapping_method,mapping_confidence)
            SELECT b.trade_date,b.symbol,b.series,MIN(l.listing_id),'UNIQUE_SYMBOL_SERIES',0.8000
            FROM daily_ohlcv b
            JOIN security_listings l
              ON l.exchange_code='NSE' AND l.segment_code='CM'
             AND l.symbol=b.symbol AND l.series=b.series
             AND b.trade_date>=l.valid_from
             AND (l.valid_to IS NULL OR b.trade_date<=l.valid_to)
            WHERE (b.isin IS NULL OR b.isin='')
              AND NOT EXISTS (
                SELECT 1 FROM daily_ohlcv_listing_map m
                WHERE m.trade_date=b.trade_date AND m.symbol=b.symbol AND m.series=b.series
              )
            GROUP BY b.trade_date,b.symbol,b.series
            HAVING COUNT(DISTINCT l.listing_id)=1
        """))
        fallback_inserted = max(int(conservative.rowcount or 0), 0)

        stats = conn.execute(text("""
            SELECT
              (SELECT COUNT(*) FROM daily_ohlcv) AS total_bars,
              (SELECT COUNT(*) FROM daily_ohlcv_listing_map) AS mapped_bars,
              (SELECT COUNT(*) FROM daily_ohlcv b LEFT JOIN daily_ohlcv_listing_map m
                 ON m.trade_date=b.trade_date AND m.symbol=b.symbol AND m.series=b.series
               WHERE m.listing_id IS NULL) AS unmapped_bars,
              (SELECT COUNT(*) FROM (
                 SELECT b.trade_date,b.symbol,b.series
                 FROM daily_ohlcv b JOIN security_listings l
                   ON l.exchange_code='NSE' AND l.segment_code='CM'
                  AND l.symbol=b.symbol AND l.series=b.series
                  AND b.trade_date>=l.valid_from
                  AND (l.valid_to IS NULL OR b.trade_date<=l.valid_to)
                 WHERE (b.isin IS NULL OR b.isin='')
                 GROUP BY b.trade_date,b.symbol,b.series
                 HAVING COUNT(DISTINCT l.listing_id)>1
               ) ambiguous) AS ambiguous_unmapped_bars
        """)).mappings().one()
    return {
        "exact_mappings_inserted": exact_inserted,
        "unique_symbol_series_mappings_inserted": fallback_inserted,
        "total_bars": int(stats["total_bars"]),
        "mapped_bars": int(stats["mapped_bars"]),
        "unmapped_bars": int(stats["unmapped_bars"]),
        "ambiguous_unmapped_bars": int(stats["ambiguous_unmapped_bars"]),
    }


def main() -> None:
    print(json.dumps(reconcile(make_engine()), indent=2))


if __name__ == "__main__":
    main()
