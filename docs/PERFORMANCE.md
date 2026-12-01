# Indicator pipeline performance notes

## Changes in this update

- The OHLCV reader now selects only the eight fields consumed by indicator calculations instead of every `daily_ohlcv` column.
- The reader orders rows by `symbol, trade_date DESC`, matching the existing `ix_daily_ohlcv_symbol_date (symbol, trade_date DESC)` index. The calculation function sorts each symbol's rows oldest-to-newest before calculating indicators.
- MySQL and SQLite snapshot upserts now use SQLAlchemy/DBAPI executemany with an upsert clause instead of constructing one very large multi-VALUES SQL statement per batch.
- The MySQL streaming reader now uses an explicit `yield_per` batch size.

No schema migration or new index is required for these changes. In particular, this update does not alter or rebuild the security-master tables, importer, historical identity records, or `daily_ohlcv_listing_map`.

## Why the process list looked slow

The indicator job intentionally streams OHLCV rows from a separate MySQL connection while it calculates and writes snapshots on another connection. A process-list entry in `Sending to client` can therefore remain visible while Python consumes the streaming result and performs calculations; its elapsed time is not necessarily pure MySQL execution time. The writer's `INSERT ... ON DUPLICATE KEY UPDATE` was previously rendered as a large multi-row SQL statement, which increases SQL construction, parsing, and packet overhead.

## Useful diagnostics (run separately in MySQL Workbench)

```sql
SHOW INDEX FROM daily_ohlcv;

EXPLAIN
SELECT trade_date, symbol, series, `open`, high, low, close, volume
FROM daily_ohlcv
WHERE series = 'EQ'
  AND trade_date <= '2026-11-27'
ORDER BY symbol, trade_date DESC;

SHOW FULL PROCESSLIST;
```

Check that the plan can use `ix_daily_ohlcv_symbol_date`. Do not add another large index until the `EXPLAIN` plan and timings show that it is necessary. Adding indexes increases bhavcopy ingestion and update costs, and prior metadata-lock contention makes unverified index DDL especially undesirable.

## Operational guidance

- Do not start a second indicator run while the first is still active.
- A first full-history calculation is expected to take longer than a daily incremental calculation.
- For a repeat calculation, pass `--start YYYY-MM-DD` to limit the snapshot dates being rewritten. The current implementation still reads historical rows for warm-up, so `--start` reduces writes but does not yet fully bound the read/calculation workload.
- The next optimization should be a tested warm-up-window reader (at least 252 trading observations plus a safety margin per symbol), preserving cumulative `history_bars` semantics and point-in-time correctness. It should be implemented separately and benchmarked before being enabled by default.
