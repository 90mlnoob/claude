# Indian Stock Market Trading Intelligence Platform

A local-first, NSE cash-equity research and trade-planning platform. It is **decision support only**: it does not connect to a broker or place orders.

## Confirmed operating configuration

- Universe: NSE cash equities (mainboard + SME tracked separately)
- Starting capital: INR 1,000,000
- Planned risk per trade: 1% of equity (INR 10,000 at the starting capital)
- Backtest friction assumption: 0.5% all-in per completed round trip (0.25% entry + 0.25% exit)
- Deployment: local development first
- Primary data frequency: daily EOD OHLCV; no tick feed
- Execution engine: deterministic Python; LLM optional for explanations only

## Current implementation status

The project now contains the NSE EOD data foundation, security master/reference-data framework, technical indicators, four deterministic stock-screening engines (Minervini, Weinstein, TraderLion-style RS and VCP), market breadth/regime, sector rotation, point-in-time fundamentals import and CAN SLIM-inspired screening, IPO listing cohorts, manual portfolio-aware trade planning, a daily-bar backtester, morning-report/data-freshness APIs and a responsive local dashboard. The current automated suite has **77 passing tests** using SQLite/synthetic fixtures. The operator has confirmed that MySQL migrations 001–009 are applied and NSE EQ bhavcopy history is loaded through 2026-11-27. This is code-level validation plus operator-reported database state; the updated parser and screening run still need to be executed in the operator's local environment. No strategy has been validated as profitable. Broker-cost estimates are indicative and should be reconciled against your contract notes. The available historical universe and raw prices may contain survivorship and corporate-action biases; see the research limitations below before interpreting any backtest or signal.

## Quick start

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -e '.[dev]'
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Apply only migrations that are genuinely missing in your database; never rerun migrations already applied. The operator's current database has migrations 001–009 installed. See `docs/completion-roadmap.md` for the operator checklist and the technical-first screening run order. Open `http://127.0.0.1:8000/dashboard/` for the responsive dashboard, `http://127.0.0.1:8000/health` for health, and `http://127.0.0.1:8000/docs` for the API.

Run a technical screening refresh after the latest EQ EOD data and NIFTY 500 benchmark have been imported:

```powershell
cd backend
python -m app.screening.run
```

This runs a preflight check, recalculates indicators and all four strategy signal sets through the latest stored EQ date, and prints a readiness report. It reads `daily_ohlcv` directly by symbol and series; security-master/listing-map coverage is not required. It does not download data. See `docs/completion-roadmap.md` for the full order.

Run tests:

```bash
cd backend
pytest
```

## Configuration

`config/defaults.yaml` is the initial product configuration. Environment variables should override secrets and environment-specific values. Never commit credentials or licensed market data.

## Project documents

- `docs/phase-1-architecture.md` — architecture, boundaries and deployment decisions
- `docs/strategy-specification.md` — strategy definitions and signal contracts
- `docs/data-governance.md` — data licensing, quality and provenance rules
- `docs/implementation-backlog.md` — phased engineering backlog and acceptance criteria
- `docs/completion-roadmap.md` — implemented capabilities, external inputs and completion gates
- `docs/technical-indicator-engine.md` — indicator definitions, warm-up rules, benchmark import and SQL verification
- `docs/decisions/ADR-0001-modular-monolith.md` — architecture decision record

## Important safeguards

- A signal is not an instruction to trade. Review the setup and execute manually through your broker.
- Position sizing is based on planned risk, but gaps, slippage, liquidity and circuits can cause losses beyond the planned amount.
- Unknown fundamental inputs remain unknown; they are not silently converted to zero.
- No live recommendation is valid unless its source data timestamp and freshness status are shown.
- Historical backtests must use point-in-time universes and point-in-time fundamentals where available.

## SQL market-data store and NSE bhavcopy ingestion

**SQL is the sole source of truth for application market data.** Screeners, indicators,
strategies, backtests and reports must use `MarketDataRepository` (or SQL queries over
its tables). They must not download NSE files or read a local CSV as a runtime fallback.
The ingestion CLI is the only component that reaches NSE.

The target database is MySQL Server 8.0 (MySQL Workbench is the SQL client). If you
already connect to a local MySQL 8.0 server from Workbench, use that server and skip
Docker. Create the database and restricted application user in a Workbench SQL tab:

```sql
CREATE DATABASE market_intelligence CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE USER 'market_app'@'localhost' IDENTIFIED BY 'choose_a_strong_password';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX ON market_intelligence.* TO 'market_app'@'localhost';
```

If you do not have a local MySQL server, use the optional Docker instance instead:

```bash
docker compose up -d mysql
cp .env.example .env
# Edit IMI_DATABASE_URL / password in .env if your local MySQL 8.0 differs.
cd backend
python --version  # PowerNSE requires Python 3.13+
pip install -e '.[dev,data]'
```

Initial 14-calendar-month backfill (downloads weekdays; exchange holidays/unpublished
reports are recorded as gaps):

```bash
IMI_DATABASE_URL='mysql+pymysql://market_app:change_me@127.0.0.1:3306/market_intelligence?charset=utf8mb4' \
  python -m app.data.ingest_bhavcopy --backfill-months 14
```

Daily incremental run (reprocesses a 10-calendar-day overlap to repair transient gaps;
if the database is empty, starts with a 14-month backfill):

```bash
python -m app.data.ingest_bhavcopy
```

Retry or repair a date/range safely; each date is atomically replaced in SQL, so repeated
runs are idempotent:

```bash
python -m app.data.ingest_bhavcopy --date 2026-11-17
python -m app.data.ingest_bhavcopy --start 2025-09-01 --end 2025-09-30
```

Tables in migration `001_market_data.sql`:

- `raw_bhavcopy`: original CSV payload, SHA-256, source format and download timestamp,
  retained for audit/reprocessing.
- `daily_ohlcv`: normalized daily prices and volumes keyed by date, symbol and series.
- `ingestion_runs`: each run's range, status, row counts and unavailable-date details.
- `data_quality_issues`: rejected row number, symbol, series, reason and source-row payload.

The parser supports legacy NSE CM bhavcopy and UDiFF CM bhavcopy. The complete original
file is retained in `raw_bhavcopy`, including every reported series and source column.
Valid rows across series are normalized into `daily_ohlcv`; malformed rows are isolated in
`data_quality_issues` and do not abort valid rows from the same date. The PNB example from
2025-09-19 is handled this way: its valid `EQ` candle is loaded, while the invalid `T0`
record (close below low) is retained as a quality issue. Strategy and screening queries
must explicitly select `series = 'EQ'`. Do not treat other series as interchangeable with
regular EQ cash-market candles.

To query bars from application code:

```python
from app.data.bhavcopy import make_engine
from app.data.repository import MarketDataRepository

repo = MarketDataRepository(make_engine())
bars = repo.history('RELIANCE', series='EQ', limit=300)
```

`PowerNSE` is an unofficial community downloader, not an NSE data license or service
level agreement. Its PyPI package is MIT-licensed and currently requires Python 3.13+.
It provides a local archive manifest and coverage-verification command. Review its
disclaimer and NSE terms before using or redistributing downloaded data. This adapter
uses PowerNSE only for acquisition; our parser, normalized schema, SQL persistence and
SQL-only repository remain our own. Review `ingestion_runs` after each run and do not run screens when the latest session is stale
or has material gaps. PowerNSE also offers `powernse verify` and `powernse status` for
checking the staged archive set; SQL ingestion status remains the platform's canonical audit.

## Security master and corporate-action foundation (migration 002)

The 14-month EQ history has been loaded by the project operator and initial checks
reported 701,172 records, 286 dates, zero duplicate keys and zero OHLCV invariant
failures. This does not yet certify exchange-calendar completeness or historical
security identity.

The next additive schema migration is `backend/sql/002_security_master_and_events.sql`.
Run it in MySQL Workbench after selecting the `market_intelligence` schema. It creates
separate, effective-dated tables for durable security identity, exchange listings,
symbol changes, status history, surveillance/trading restrictions, per-session
exceptions, corporate actions, exchange calendar, bar-to-listing mapping, adjusted
OHLCV, and security-master import provenance.

**Migration 002 does not modify, re-key, update or delete `daily_ohlcv`.** It is safe
to apply while preserving the existing 14-month history. It does not yet download or
populate instrument-master, surveillance or corporate-action records. Those importers
and the historical bar-to-listing reconciliation job are the next code deliverables.
See `docs/security-master-data-model.md` and
`docs/decisions/ADR-0002-effective-dated-security-master.md` for the design and
isolation rules.

## NSE security master import (migration 002)

The security-master importer is a separate ingestion command. It does not modify
`daily_ohlcv`; it creates/updates security identities and effective-dated NSE listings,
retains every source row in `security_master_source_records`, and optionally maps
existing OHLCV rows through `daily_ohlcv_listing_map`.

1. Open the official [NSE Securities Available for Trading page](https://www.nseindia.com/market-data/securities-available-for-trading) or [NSE All Reports](https://www.nseindia.com/all-reports).
2. Download the latest **CM - MII - Security File (.gz) (NSE Listed securities)**. Do not select the separate file that also includes BSE-exclusive securities for this NSE-only importer.
3. Save the downloaded `.csv.gz` file locally. Do not unzip it; the importer reads gzip files directly.
4. From `backend`, run (replace the path/date with your actual file and its report date):

```powershell
python -m app.data.security_master --file "D:\Downloads\NSE_CM_security_17112026.csv.gz" --effective-date 2026-11-17 --market-board MAINBOARD
```

For the NSE Equity-segment CSV from the Securities Available for Trading page, the same
command works with the `.csv` path. For the separate SME file, use `--market-board SME`.

The importer:

- identifies securities by ISIN and creates separate NSE CM listing rows by symbol/series;
- retains source rows, file SHA-256, import counts and rejected-row details;
- handles a detected same-ISIN ticker change by closing the prior listing and recording
  a symbol-history event (the inferred event should be checked against NSE's official
  Changes in Symbols report);
- maps existing OHLCV rows only where symbol, series and effective dates match;
- never updates, deletes or rewrites raw OHLCV prices.

Inspect the run after import:

```sql
SELECT * FROM security_master_import_runs ORDER BY id DESC LIMIT 5;
SELECT market_board, series, COUNT(*) AS listings
FROM security_listings GROUP BY market_board, series ORDER BY market_board, series;
SELECT COUNT(*) AS mapped_bars FROM daily_ohlcv_listing_map;
SELECT COUNT(*) AS unmapped_bars
FROM daily_ohlcv b
LEFT JOIN daily_ohlcv_listing_map m
  ON m.trade_date=b.trade_date AND m.symbol=b.symbol AND m.series=b.series
WHERE m.listing_id IS NULL;
```

A current snapshot cannot, by itself, establish the complete historical listing/suspension
history. The importer therefore does not invent historical listing dates: when the source
does not provide a listing date, `valid_from` uses the first observed date for that
symbol/series in the existing OHLCV table (while `listing_date` remains NULL). Historical
symbol changes, suspensions, GSM/ASM and corporate actions require their own official
historical source imports before historical universe/backtest claims are made.

NSE's official site publishes the daily CM MII security file and current securities
available-for-trading files; NSE's circular identifies the daily file nomenclature
`NSE_CM_security_ddmmyyyy.csv.gz`. The page also lists separate symbol/company-name
change files. See the official [NSE All Reports](https://www.nseindia.com/all-reports),
[Securities Available for Trading](https://www.nseindia.com/market-data/securities-available-for-trading),
and [NSE circular on MII security-file dissemination](https://nsearchives.nseindia.com/content/circulars/MSD60315.pdf).


## Reference-data ingestion and reconciliation (migration 003)

Migration `backend/sql/003_reference_data_imports.sql` adds isolated audit tables for
surveillance, corporate-action, symbol-change and trading-calendar imports. It does
not modify `daily_ohlcv`, migration 002 tables, or any existing OHLCV values. Apply
this migration once after 002.

New commands (from `backend` with `.venv` active):

```powershell
# Import the current NSE listed-security MII file (not BSE-exclusive combined file)
python -m app.data.security_master --file "D:\Downloads\NSE_CM_security_DDMMYYYY.csv.gz" --effective-date YYYY-MM-DD --market-board MAINBOARD

# Import normalized reference-data CSVs using the templates under data/templates
python -m app.data.reference_data --kind symbol-changes --file "D:\MarketData\symbol_changes_normalized.csv"
python -m app.data.reference_data --kind surveillance --file "D:\MarketData\surveillance_normalized.csv"
python -m app.data.reference_data --kind corporate-actions --file "D:\MarketData\corporate_actions_normalized.csv"
python -m app.data.reference_data --kind calendar --file "D:\MarketData\nse_calendar_normalized.csv"

# Map existing bars to effective-dated listings, without rewriting bars
python -m app.data.reconcile_security_listings

# Print a SQL-only data-quality and mapping-coverage report
python -m app.data.data_quality_report --series EQ
```

The reference-data importer is intentionally offline. Download official NSE reports
manually and normalize them to the documented CSV contracts in
`docs/reference-data-imports.md`; it does not scrape undocumented endpoints or assume
that a file layout is stable. Example templates are illustrative, not actual exchange
records. Surveillance and corporate-action imports are event-dated and listing-scoped.
Corporate-action imports default to `REVIEW_REQUIRED`; no adjusted prices are calculated
until an action-specific adjustment has been verified. See
`docs/reference-data-imports.md` for sources and CSV columns, and
`docs/next-session-runbook.md` for the exact consolidated Windows steps from the
previous setup session.


## Technical indicator engine (migration 004)

The next additive migration is `backend/sql/004_technical_indicators.sql`. It creates separate index-history, benchmark-import audit, indicator-run and indicator-snapshot tables. It does not modify raw `daily_ohlcv` or the security-master tables. See `docs/technical-indicator-engine.md` and the expanded `docs/next-session-runbook.md`.

Implemented indicators include SMA 20/50/100/150/200, provisional week-to-date 30-week SMA and four-week slope, Wilder RSI(14), MACD(12/26/9), Wilder ATR(14), 252-session high/low, prior-20-session average volume and volume ratio, NIFTY 500 relative strength for 63/126/252 sessions, weighted RS composite and cross-sectional percentile ranks.

To calculate RS, first import at least 260 sessions of NIFTY 500 index history into SQL using the normalized NSE index-history CSV importer:

```powershell
python -m app.data.benchmark_data --file "D:\MarketData\NIFTY_500_history.csv" --index-code NIFTY_500 --index-name "Nifty 500" --benchmark
python -m app.indicators.compute --series EQ --benchmark NIFTY_500 --end 2026-11-17
```

The calculation engine reads only SQL. The CSV is used only by the benchmark ingestion command. If benchmark history is not present, non-RS indicators are calculated and the run records a warning; RS fields remain NULL. The initial implementation uses raw OHLCV (`price_basis=RAW`) because corporate-action adjusted prices are not yet validated. These are indicator features. The initial Minervini and Weinstein evaluators are now implemented as separate SQL-backed research screens; backtesting and validated adjusted-price support remain future work.

## Deterministic strategy engines (migration 005)

The project now includes four deterministic screens: Minervini Trend Template,
Weinstein Stage Analysis, TraderLion-style relative-strength leadership, and a
conservative VCP setup/breakout approximation. Results persist in `strategy_signals`
with run history in `strategy_runs`. Minervini/Weinstein/RS use stored SQL indicator
snapshots; VCP also streams raw daily OHLCV from `daily_ohlcv`. Apply
`backend/sql/005_strategy_engines.sql` once after migration 004, then run from `backend`:

```powershell
python -m app.strategies.compute --series EQ --end 2026-11-17
```

See `docs/strategy-engine.md` for the exact rules, SQL verification queries, API
endpoint and important limitations. VCP uses trailing 10-session range contractions, volume dry-up, a prior 20-session
pivot, and a volume-confirmed breakout; it is an explicit first-pass approximation,
not a visual chartist's VCP label. TraderLion-style RS leadership requires a high
cross-sectional percentile, non-falling 20-session rank, and positive 63/126/252-day
relative performance. Neither screen reproduces proprietary ratings. These are
research screens, not automated trades.

## Research analytics additions (market context, fundamentals, IPO, risk and backtesting)

The research API now includes market breadth/regime, sector-index rotation, CAN SLIM-inspired fundamentals, IPO listing cohorts, manual trade planning, reproducible backtest metrics, a morning report and data-freshness checks.

### Apply migration

After migrations 001–005, apply `backend/sql/006_research_analytics.sql` in MySQL Workbench. It creates only `security_fundamentals_quarterly` and `research_backtest_runs`; it does not rewrite OHLCV or existing indicator/signal data.

### Fundamental data import

Fundamentals are intentionally provider-neutral. Populate the CSV using a licensed data source or verified company filings; `reported_date` is the date information became public and is used for point-in-time queries. Do not use fiscal-period end as an availability date.

```powershell
cd backend
python -m app.fundamentals.import_csv --file ..\data\your_fundamentals.csv --source-name YOUR_PROVIDER
```

Template: `data/templates/fundamentals_quarterly.csv`. The importer upserts by `(symbol, fiscal_period_end, reported_date)`. The CAN SLIM-inspired evaluator is a screening heuristic; it is not a complete interpretation of all CAN SLIM factors. Missing inputs remain missing and insufficient coverage returns `NOT_EVALUABLE`.

### Sector rotation

Import NSE sector-index history into `market_indices` and `index_ohlcv` using the existing benchmark importer or a provider-specific importer. Use consistent index codes such as `NIFTY_IT`, `NIFTY_BANK`, `NIFTY_AUTO`, etc. Broad indices are excluded from the sector ranking. Sector results are only as complete as the index series imported.

### API additions

- `GET /api/v1/market/regime?as_of=YYYY-MM-DD&series=EQ`
- `GET /api/v1/market/sector-rotation?as_of=YYYY-MM-DD`
- `GET /api/v1/fundamentals/{symbol}/can-slim?as_of=YYYY-MM-DD`
- `GET /api/v1/ipo/listings?as_of=YYYY-MM-DD&board=SME`
- `POST /api/v1/risk/trade-plan`
- `POST /api/v1/backtests/run`
- `GET /api/v1/dashboard/morning-report?as_of=YYYY-MM-DD`
- `GET /api/v1/data/freshness?series=EQ`

Backtest request example:

```json
{
  "strategy_code": "VCP_BREAKOUT",
  "series": "EQ",
  "start_date": "2026-01-01",
  "end_date": "2026-11-17",
  "initial_capital_inr": 1000000,
  "risk_pct": 1.0,
  "stop_atr_multiple": 2.0,
  "reward_risk": 2.0,
  "max_holding_sessions": 40,
  "brokerage_bps": 3,
  "slippage_bps": 5,
  "max_positions": 8,
  "max_portfolio_heat_pct": 6.0
}
```

Backtests enter at the next session open after a close-confirmed signal. If a bar touches both stop and target, the stop is assumed first. A backtest run's parameters and headline metrics are stored in `research_backtest_runs`; trades and equity curve are returned in the API response.

### Important research limitations

- Backtest output is not evidence of future profitability. It currently uses the database's available universe, which may have survivorship bias unless point-in-time listing membership is complete.
- Raw OHLCV remains the active price basis. Splits, bonuses, dividends and other corporate actions can distort long lookbacks until adjusted data is validated.
- Transaction-cost defaults are editable assumptions, not a definitive current NSE fee schedule. Add current brokerage, STT, exchange charges, GST, stamp duty, slippage and liquidity-specific market impact before relying on results.
- The backtester is a simplified daily-bar cash-equity simulator. It does not model partial fills, circuit locks, auction sessions, intraday order queue, taxes for an individual account, or portfolio rebalancing.
- Market-regime breadth uses the available EQ indicator snapshot universe, not a fully point-in-time historical constituent set. Missing data is excluded and shown through coverage.
- Sector rotation requires imported sector-index history. It does not infer sector membership from ticker names.
- IPO history is sourced from effective-dated security listings and available EOD bars; missing listing dates or fewer than 20 observations are explicitly marked.
- Fundamental data has no bundled provider or automatic scraping. Import only licensed, validated and timestamped public information.
- Trade plans are review aids only. No broker integration or order placement exists; execution remains manual.


## Broker cost estimation and Screener.in fundamentals

- Broker estimates: `POST /api/v1/brokers/estimate-costs` with broker `ZERODHA` or `GROWW`, buy/sell values and optional delivery DP fee.
- Broker profiles: `GET /api/v1/brokers/profiles`.
- Per-trade journal metadata: optional `broker_code` and `fees_inr`; apply migration 008 after 007.
- Screener CSV schema and point-in-time date rules: `docs/screener-data-guide.md` and `docs/templates/screener_fundamentals_import_template.csv`.
- Keep the app local: bind Uvicorn to `127.0.0.1`, not `0.0.0.0`; MySQL's Docker port is already loopback-only.

## NSE universe and index-constituent refresh

The project can persist current NSE EQ universe rows and index constituent snapshots using the community `nselib` package (Apache-2.0 library; NSE data terms still apply). The adapter uses `nselib.capital_market.equity_list()` and `nselib.indices.index_list()` / `constituent_stock_list()` for `SectoralIndices` and `BroadMarketIndices` by default. Thematic and strategy indices can be included explicitly.

Install the optional data dependencies from `backend`:

```powershell
pip install -e ".[data]"
```

Apply `backend/sql/009_nse_universe_index_memberships.sql` after migrations 001–008, then refresh:

```powershell
python -m app.data.nse_universe_sync
# Optional: include thematic and strategy indices too
python -m app.data.nse_universe_sync --categories SectoralIndices,BroadMarketIndices,ThematicIndices,StrategyIndices
```

The sync stores append-only snapshots in `nse_universe_symbols`, `nse_universe_indices`, and `nse_universe_index_memberships`, with import-run audit in `nse_universe_sync_runs`. A repeat sync on the same date upserts that day's snapshot; previous dates are retained. EQ-only filtering is applied. To define actively traded securities, intersect the current EQ universe snapshot with recent `daily_ohlcv` observations.

API:

- `POST /api/v1/universe/nse-index-constituents/sync` — trigger a refresh (local-only use; do not expose unauthenticated to the internet).
- `GET /api/v1/universe/nse-index-constituents` — inspect stored memberships; supports `index_category`, `symbol`, `snapshot_date`.
- `GET /api/v1/market/sector-rotation/constituents` — equal-weighted sectoral-index constituent returns and breadth versus NIFTY 500.

Important scope: sectoral index membership is not identical to NSE's complete four-level company industry-classification master. The stored sector is the sectoral-index name for members of that index; a stock can belong to more than one index, and many EQ stocks may not be members of any sectoral index. Raw member payloads and `industry` values returned by the source are retained. Do not infer a universal exclusive sector for unmapped symbols. This source is a current snapshot, not historical point-in-time membership before the first refresh.

## Sector rotation and rankings

Sector rotation uses official NSE sector-index OHLCV as the primary price series when imported. The sector index methodology determines its constituent weights; the platform does not guess market-cap weights. When official index history is unavailable, an equal-weighted constituent return is shown explicitly as a fallback proxy. Constituent breadth (% above 50DMA/200DMA) is used as confirmation.

The transparent sector score is 80% cross-sector percentile of Nifty 500-relative performance and 20% constituent breadth. Relative performance uses four non-overlapping 63-session periods weighted 40/20/20/20. The RRG-style map uses a 13-week/26-week relative-strength ratio and four-week momentum. This is an in-house approximation, not MarketSmith's proprietary Industry Group Rank or the proprietary JdK RRG formula. See `docs/sector-rotation-methodology.md`.

To sync current constituents and EQ universe:

```powershell
python -m app.data.nse_universe_sync
```

To fetch official daily OHLCV for all NSE sectoral indices using `nselib`:

```powershell
python -m app.data.nse_sector_index_history --from-date 2025-09-17 --to-date 2026-11-27
```

Then calculate sector ranks:

```text
GET /api/v1/market/sector-rotation/constituents
```

The first command stores current index-membership snapshots; the second stores official index price histories in the existing `market_indices` and `index_ohlcv` tables. Both can be rerun safely for overlapping dates.
