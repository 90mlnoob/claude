# Benchmark setup and dashboard diagnostics

## Recommended benchmark

The default benchmark is `NIFTY_50`. Set `IMI_BENCHMARK_INDEX=NIFTY_500` in the backend `.env` if a Nifty 500 CSV is available and preferred. The code accepts either code; indicators, screening preflight, market regime, sector rotation and dashboard freshness use the same configured code.

Use the official NSE Indices historical data page: https://www.niftyindices.com/reports/historical-data

Select **Historical Index Data**, choose the broad-market index family, select **Nifty 50** (or **Nifty 500**), and export CSV for 2025-09-17 through 2026-11-27 (or a longer period if available). The importer expects Date, Open, High, Low, Close; Volume and Turnover are optional. The parser accepts common date formats such as `17-Nov-2026` and `2026-11-17`.

From `backend/` run:

```powershell
python -m app.data.benchmark_data --file "D:\MarketData\NIFTY_50_history.csv" --index-code NIFTY_50 --index-name "Nifty 50" --benchmark
```

Then verify in MySQL Workbench:

```sql
SELECT index_code, COUNT(*) AS rows_count,
       MIN(trade_date) AS first_date, MAX(trade_date) AS latest_date
FROM index_ohlcv
WHERE index_code = 'NIFTY_50'
GROUP BY index_code;
```

At least 252 trading sessions are recommended for 63/126/252-session relative strength. The local EQ history begins 2025-09-17, so import at least that full date range to align with the stock history.

## Recompute after importing the benchmark

Add this to `backend/.env` without replacing any existing settings:

```dotenv
IMI_BENCHMARK_INDEX=NIFTY_50
```

For a latest-session refresh only (using full prior history for warm-up):

```powershell
python -m app.indicators.compute --series EQ --benchmark NIFTY_50 --start 2026-11-27 --end 2026-11-27
python -m app.strategies.compute --series EQ --start 2026-11-27 --end 2026-11-27
```

Or run the combined pipeline:

```powershell
python -m app.screening.run --series EQ --benchmark NIFTY_50 --start 2026-11-27 --end 2026-11-27
```

The indicator engine still reads the historical stock bars needed for warm-up and 52-week calculations, but writes the requested snapshot date. Strategy evaluation likewise reads history and writes only the requested signal date.

## Dashboard

Start from `backend/`:

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/dashboard/ and hard-refresh with Ctrl+F5 after replacing files.

The market-regime API previously loaded every historical indicator snapshot into Python just to calculate the latest day's breadth. It now obtains the latest date in SQL and loads only that date's cross-section. Dashboard requests are independent: a failing screener endpoint no longer leaves the strategy and market panels stuck in their loading state. API errors are shown in a dashboard diagnostics panel.
