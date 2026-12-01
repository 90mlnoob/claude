# Technical Indicator Engine

## Scope and operating rules

The indicator engine is deterministic Python code. It reads daily equity bars and benchmark index bars from SQL only. Equity bars are selected directly from `daily_ohlcv` by `symbol + series`; neither `security_listings` nor `daily_ohlcv_listing_map` is joined. A bar present in bhavcopy can therefore be analysed even when its security-master mapping is unresolved. It does not download exchange data and does not read CSV files at calculation time. The separate benchmark importer is the only component that reads a downloaded index-history CSV and persists it into SQL.

The first implementation stores snapshots in `technical_indicator_snapshots` and run metadata in `technical_indicator_runs`. Migration `004_technical_indicators.sql` is additive and does not modify `daily_ohlcv`, security identity, listings, or corporate actions.

### Implemented indicators

- Daily simple moving averages: 20, 50, 100, 150 and 200 observations.
- Weekly 30-week simple moving average from weekly closing prices. The current week is treated as a provisional week-to-date close; this is appropriate for an EOD snapshot but is not a completed-week-only series.
- Four-week percentage slope of the 30-week average, comparing the current 30-week average with its value four weekly observations earlier.
- Wilder RSI(14).
- MACD(12, 26, 9), using EMA seeds based on the first available period SMA.
- Wilder ATR(14) and ATR as a percentage of close.
- 52-week high/low using 252 observed equity sessions; values remain NULL until 252 bars exist.
- 20-session average volume using the **preceding** 20 observations, excluding today's volume, and today's volume ratio against that average.
- Relative strength versus a selected benchmark for 63, 126 and 252 benchmark sessions. It is measured as stock price relative-performance versus benchmark performance, expressed as percentage outperformance. A stock start price is the last observed close on or before the benchmark period's start date; it must be no more than seven calendar days stale.
- Weighted RS composite: 20% / 30% / 50% for 63 / 126 / 252 sessions. All three horizons must be available.
- Cross-sectional RS percentile per date, with average ranks for ties.

### Warm-up and point-in-time behaviour

The engine processes only bars dated on or before the requested end date. A snapshot for a date never reads a later bar. For a requested start date, it loads earlier SQL history for indicator warm-up and only writes snapshots from the requested start onward. For strategy simulation, a signal computed using a day's closing price must not be filled at that same close unless a separate execution model explicitly supports that assumption; the default backtest fill should be the next eligible session.

NULL means insufficient history or missing benchmark alignment. It is not converted to zero. The engine records `history_bars`, `weekly_history_bars`, `benchmark_code`, `price_basis`, and calculation version.

### Price adjustment caveat

The first run uses `price_basis=RAW` because the corporate-action importer and adjustment-factor validation have not yet been completed. Raw exchange OHLCV is preserved. Raw-price moving averages and 52-week ranges can be distorted by splits, bonuses and consolidations. These snapshots are therefore a technical-engine foundation, not yet production-grade adjusted technical history. The CLI rejects any non-RAW basis until the adjustment pipeline is validated. Do not use these snapshots for final backtest conclusions across corporate-action dates.

## Benchmark history import

The benchmark importer accepts an NSE index-history CSV with date, open, high, low and close fields. It recognizes common NSE headings such as `Index Date`, `Open Index Value`, `High Index Value`, `Low Index Value`, and `Closing Index Value`. The importer stores the source SHA-256 and every source row (including rejected rows) in SQL. NSE turnover columns labelled in crore rupees are converted to INR before storage.

Canonical index codes used by this project are `NIFTY_50`, `NIFTY_500`, `NIFTY_MIDCAP_150`, and `NIFTY_SMALLCAP_250`. Import at least 260 sessions for NIFTY_500 to calculate all three RS horizons. Import the same period as the equity history, ideally with a small warm-up buffer.

Example:

```powershell
python -m app.data.benchmark_data `
  --file "D:\MarketData\NIFTY_500_history.csv" `
  --index-code NIFTY_500 `
  --index-name "Nifty 500" `
  --benchmark
```

The CSV is only an ingestion input. Analytics read `index_ohlcv` from SQL.

## Calculate snapshots

```powershell
# Recalculate all available EQ history through the selected end date
python -m app.indicators.compute --series EQ --benchmark NIFTY_500 --end 2026-11-17

# Recalculate a date window; earlier rows remain available as warm-up history
python -m app.indicators.compute --series EQ --benchmark NIFTY_500 --start 2026-01-01 --end 2026-11-17
```

If the benchmark is not imported, all non-RS indicators are still calculated and the run is marked `COMPLETED_WITH_WARNINGS`; RS fields remain NULL. Do not interpret missing RS as weak relative strength.

The job deletes and rebuilds only the selected series' indicator snapshots in the requested date window. It does not change source OHLCV or other series. The calculation and writes are transactionally grouped; the MySQL reader uses a separate streaming connection so it does not mix a server-side cursor with writes on one connection.

## Verification queries

```sql
SELECT * FROM technical_indicator_runs ORDER BY id DESC LIMIT 5;

SELECT COUNT(*) AS snapshots,
       MIN(trade_date) AS first_date,
       MAX(trade_date) AS last_date,
       COUNT(sma_200) AS rows_with_sma_200,
       COUNT(relative_strength_composite) AS rows_with_rs
FROM technical_indicator_snapshots
WHERE series = 'EQ';

SELECT trade_date, symbol, close, sma_50, sma_150, sma_200,
       weekly_sma_30, weekly_sma_30_slope_4w_pct,
       rsi_14, macd_line, macd_signal, atr_14,
       high_52w, low_52w, volume_ratio_20,
       relative_strength_63, relative_strength_126,
       relative_strength_252, rs_percentile, price_basis
FROM technical_indicator_snapshots
WHERE symbol = 'RELIANCE' AND series = 'EQ'
ORDER BY trade_date DESC LIMIT 5;

SELECT trade_date, COUNT(*) AS ranked_symbols,
       MIN(rs_percentile) AS min_percentile,
       MAX(rs_percentile) AS max_percentile
FROM technical_indicator_snapshots
WHERE series = 'EQ' AND rs_percentile IS NOT NULL
GROUP BY trade_date ORDER BY trade_date DESC LIMIT 10;
```

## Known non-goals

This delivery does not implement Minervini/Weinstein screening rules, market regime, sector rotation, VCP, fundamentals, adjusted-price calculations, backtesting, or a charting UI. It also does not acquire NIFTY_500 index data automatically; the operator must obtain a valid index-history file and import it. Those are separate follow-on milestones.
