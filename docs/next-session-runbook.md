# Next-session runbook — symbol-first technical screening

This runbook reflects the operator's latest confirmed local state. Do not repeat the
historical bhavcopy backfill, migrations, or security-master import.

## Confirmed local state

- Project path: `D:\projects\MarketScreening\claude-trading-platform`
- Backend: `backend`; Python 3.13 virtual environment: `backend\.venv`
- MySQL Server 8.0.27; database: `market_intelligence`
- Migrations 001–009 have already been applied.
- `daily_ohlcv` contains approximately 720,562 `EQ` bars from 2025-09-17 through
  2026-11-27.
- NSE MII security master dated 2026-11-26 was imported successfully. The parser
  accepted 18,974 ordinary-equity rows and rejected deleted/non-equity/invalid rows.
- `daily_ohlcv_listing_map` has 616,129 mappings; 104,433 `EQ` bars remain unmapped.
  This is a diagnostic security-master reconciliation figure, not an analytics gate.
- Historical symbol transitions and remaining unmatched identities are intentionally
  unresolved. Do not attempt to infer or force mappings from ISIN suffixes.

## Key design decision: technical analysis is symbol-first

Technical indicators and the four deterministic technical strategies read directly
from `daily_ohlcv`, grouped by `symbol + series`. They do not join
`security_listings` or `daily_ohlcv_listing_map`. Therefore, a bar present in NSE
bhavcopy can be analysed even if its security-master mapping is unresolved.

Use `series='EQ'` for the current stock-screening run. ETFs and other instrument
classes should be classified separately before treating their signals as stock
recommendations. Security-master mappings remain useful for future corporate-action,
portfolio, event and historical-identity workflows, but they do not block this
technical screening milestone.

## 1. Preserve the local environment

Before extracting an updated project archive, back up the database and source folder.
Keep the existing `.env` and `.venv` folders. Do not replace local credentials or
recreate the database. No migration is required for the symbol-first screening change.

## 2. Activate the backend environment

In PowerShell:

```powershell
cd D:\projects\MarketScreening\claude-trading-platform\backend
.\.venv\Scripts\Activate.ps1
```

## 3. Confirm the latest bhavcopy date

```sql
SELECT series, COUNT(*) AS bars,
       MIN(trade_date) AS first_date,
       MAX(trade_date) AS last_date,
       COUNT(DISTINCT symbol) AS symbols
FROM daily_ohlcv
WHERE series = 'EQ'
GROUP BY series;
```

Expected latest date from the last confirmed ingestion: `2026-11-27`.
If the latest trading session is newer, run the incremental ingestion command only:

```powershell
python -m app.data.ingest_bhavcopy
```

Do not rerun `--backfill-months 14`.

## 4. Import NIFTY 500 benchmark only if it is not already present

Check first:

```sql
SELECT index_code, COUNT(*) AS sessions,
       MIN(trade_date) AS first_date,
       MAX(trade_date) AS last_date
FROM index_ohlcv
GROUP BY index_code;
```

If `NIFTY_500` is missing or incomplete, import the operator's official historical CSV:

```powershell
python -m app.data.benchmark_data `
  --file "D:\MarketData\NIFTY_500_history.csv" `
  --index-code NIFTY_500 `
  --index-name "Nifty 500" `
  --benchmark
```

Without benchmark history, non-RS indicators still calculate; relative-strength fields
remain NULL and the run records a warning. Do not interpret NULL as zero.

## 5. Run indicators and all four strategies

The one-command pipeline performs a preflight, calculates indicators, calculates
Minervini, Weinstein, TraderLion-style RS and VCP signals, and prints readiness:

```powershell
python -m app.screening.run --series EQ --benchmark NIFTY_500 --end 2026-11-27
```

This reads the already-ingested SQL data. It does not download bhavcopy files and does
not require any listing-map rows. With no `--start`, it rebuilds the available history
through the requested end date, including warm-up history.

## 6. Verify generated analysis

```sql
SELECT * FROM technical_indicator_runs ORDER BY id DESC LIMIT 3;

SELECT COUNT(*) AS snapshots,
       MIN(trade_date) AS first_date,
       MAX(trade_date) AS last_date,
       COUNT(sma_200) AS rows_with_sma_200,
       COUNT(relative_strength_composite) AS rows_with_rs
FROM technical_indicator_snapshots
WHERE series = 'EQ';

SELECT strategy_code, status, COUNT(*) AS signal_rows,
       MAX(signal_date) AS latest_signal_date
FROM strategy_signals
WHERE series = 'EQ'
GROUP BY strategy_code, status
ORDER BY strategy_code, status;
```

The `latest_signal_date` should reach the latest stored `EQ` date. Symbols with fewer
than 200/252 observations will naturally have incomplete long-horizon features.

## 7. Start the dashboard

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open:

- Dashboard: `http://127.0.0.1:8000/dashboard/`
- Health: `http://127.0.0.1:8000/health`
- API docs: `http://127.0.0.1:8000/docs`
- Screener: `http://127.0.0.1:8000/api/v1/screener?series=EQ&limit=200`

## Deferred — do not block technical screening

- Reconcile the remaining unmapped bars and historical ticker transitions.
- Build a separate ETF/instrument classification and screening universe.
- Import authoritative symbol-change and corporate-action history.
- Validate adjusted OHLCV before using adjusted prices for long-horizon returns/backtests.
- Complete point-in-time universe and corporate-action bias checks before relying on
  historical backtest performance.

## Safety boundaries

- Never delete or rewrite raw `daily_ohlcv` as part of security-master work.
- Do not automatically close old listing records from one snapshot showing multiple
  symbols for one ISIN; use authoritative symbol-history evidence.
- A technical signal is decision support, not an instruction to trade. All trades remain
  manual through the user's broker.
