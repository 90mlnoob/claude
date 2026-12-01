# Completion roadmap and operator inputs

This document separates code that can be built from the local repository from capabilities that require exchange/vendor data, operator decisions, or validation on the operator's machine.

## Implemented in the current codebase

- NSE EOD bhavcopy ingestion and normalized SQL OHLCV storage; ingestion is separate from analytics.
- Security-master/reference-data schema and importers for normalized security, symbol-change, surveillance, corporate-action and calendar files. Historical completeness depends on obtaining and importing the source files.
- Technical indicators, benchmark histories, Minervini, Weinstein, TraderLion-style RS and VCP strategies.
- Market breadth/regime, sector-index rotation, point-in-time fundamentals CSV import and CAN SLIM-inspired evaluator, IPO cohorts, composite screener.
- Manual trade sizing/guardrails, daily-bar research backtest, morning report, freshness endpoint and local dashboard.
- **New in this build:** manual paper-trade journal (record actual manually executed entries/exits; open risk, exposure, mark-to-market and realized/unrealized P&L) and portable SQL OHLCV quality endpoint.

## Can be implemented with code now, but requires no new paid data feed

1. Better research validation: walk-forward/out-of-sample reports, parameter stability, benchmark comparison, bootstrap confidence intervals and trade-level diagnostics. Results will remain conditional on the quality and historical coverage of current inputs.
2. More robust backtest execution assumptions: configurable Indian transaction-cost schedule, slippage models, gap/circuit/partial-fill scenarios and cash/position constraints. Statutory rates must be confirmed and versioned by effective date before any cost schedule is presented as authoritative.
3. Operational automation: Windows Task Scheduler scripts, daily ingestion/indicator/strategy/report pipeline, run logs, retries and failure notifications. Actual scheduling/notifications require the operator to configure the machine and chosen notification channel.
4. Dashboard improvements: richer charts, filtering, saved watchlists, portfolio edits and downloadable reports.
5. Security hardening: role/authentication for LAN exposure, audit logging, secret rotation, backup/restore drills and health checks. Localhost-only use can proceed without external identity providers.
6. Portfolio accounting refinements: corporate-action-aware holdings, dividends, taxes, fees, partial exits and broker contract-note reconciliation. The latter requires contract-note examples and broker-specific formats.

## Requires operator data or explicit decisions

| Item | Required input | Why it matters |
|---|---|---|
| Current and historical NSE security master | Official daily security files, symbol changes and delisting/suspension history | Correct instrument identity and point-in-time universe |
| Corporate-action adjusted history | Official/vendor corporate-action events and adjustment convention | Prevent false splits/gaps and biased long-term indicators |
| Exchange calendar | NSE trading calendar including special sessions | Session-aware freshness and gap detection |
| Sector mapping | Effective-dated symbol/ISIN-to-industry mapping, or approved sector taxonomy/provider | Stock-level sector exposure and sector component in composite score |
| Sector-index coverage | Approved list of NSE sector/industry index codes and full history | Sector rotation rankings beyond whatever indices have been imported |
| Fundamentals | Licensed vendor or normalized filings data with actual publication/availability dates | Reliable CAN SLIM and point-in-time fundamental backtests |
| IPO reference data | IPO issue/listing dates, issue price, board, offer details and historical symbol mapping | Listing return calculations and IPO cohort analytics |
| Broker cost assumptions | Broker name, brokerage plan, exchange/SEBI/GST/STT/stamp-duty assumptions and effective dates | Accurate net returns and trade planning costs |
| Portfolio reconciliation | Existing holdings, actual fills, fees, dividends and preferred journal convention | Starting portfolio and accurate realized/unrealized P&L |
| Deployment/alerts | Windows/Linux choice, local vs LAN access, email/Telegram/etc. and credentials | Scheduling, access controls and notifications |
| Research acceptance criteria | Strategy holding period, benchmark, drawdown tolerance, liquidity floor, SME inclusion policy | Meaningful walk-forward validation and go/no-go thresholds |

## Recommended completion sequence

### Gate 0 — Stabilize local environment
- Confirm MySQL connection and latest stored `daily_ohlcv` date.
- Back up the database before any future schema migration.
- The operator has confirmed migrations 001–009 are already installed; do not rerun them.

### Gate 1 — Start technical screening (does not wait for full identity reconciliation)
- Use `daily_ohlcv` directly by `symbol + series` for indicators and technical strategies.
- Calculate Minervini, Weinstein, TraderLion-style RS and VCP signals for `series='EQ'`.
- Treat `daily_ohlcv_listing_map` coverage as a diagnostic only, not a screening prerequisite.
- Keep ETFs and other instrument classes in a separate universe before presenting stock signals.
- Defer unresolved historical ticker mappings, symbol changes and corporate-action adjustments to the data-integrity workstream.
- Do not certify historical backtests until point-in-time constituent coverage and corporate-action bias are quantified.

### Gate 2 — Research validity
- Add walk-forward folds with strict chronological boundaries.
- Compare against Nifty 500 and buy-and-hold/benchmark baselines.
- Include costs, liquidity and execution stress scenarios.
- Report sample size, exposure, turnover, drawdown duration, expectancy, profit factor, tail loss and parameter sensitivity.
- Freeze strategy versions and retain run parameters/data cut-off for reproducibility.

### Gate 3 — Fundamental and sector intelligence
- Select a licensed fundamentals provider or provide normalized data exports.
- Select the sector taxonomy and provide historical symbol-to-sector mapping.
- Import the approved NSE sector-index histories.
- Add point-in-time industry leadership and fundamental trend screens.

### Gate 4 — Daily operating product
- Configure scheduled EOD ingestion and sequential indicator/strategy/report jobs.
- Add saved watchlists, alert routing, dashboard charts and report export.
- Add backup/restore and operational monitoring.

## Current limitations to keep visible

- The current universe can contain survivorship bias; the current security-master snapshot is not a full historical constituent history.
- Raw OHLCV is not certified corporate-action adjusted.
- Sector rotation is index-based; stock-level sector mapping is not yet authoritative.
- Fundamentals are only as complete and accurate as the supplied CSV source. A reported date must be the true public availability date, not merely the fiscal period end.
- The backtester is a daily-bar research simulator. It is not a broker fill simulator and does not yet model circuits, partial fills or fully versioned statutory costs.
- No feature in this application submits orders. Paper-trade journal rows are operator-entered records of manual executions.


## Immediate screening mode (technical-first, latest EOD)

The platform can start screening without Screener.in fundamentals or complete
security-master mapping. The technical-first screen uses the latest `EQ` OHLCV directly
by symbol and series, NIFTY 500 benchmark history, technical snapshots, and persisted
strategy signals. Listing-map coverage is diagnostic only. Fundamentals and sector strength are optional inputs;
when absent, those score components remain unknown and the composite score reports
reduced coverage rather than treating missing data as a failure.

### Minimum data needed

1. `daily_ohlcv`: latest NSE EQ daily bars for the active universe. The operator's
   reported 14-month history (286 sessions through 2026-11-17) is enough for 200-day
   moving averages and 252-session highs/lows where a symbol has complete history.
2. `index_ohlcv`: NIFTY 500 daily history with at least 252 sessions for full relative
   strength horizons.
3. `technical_indicator_snapshots`: recomputed through the latest available EQ date.
4. `strategy_signals`: Minervini, Weinstein, TraderLion RS and VCP recomputed through
   that same date.
5. Required indicator/strategy tables exist (the operator has confirmed migrations 001–009 are already applied). Listing-map coverage is not required.

### Run order (PowerShell, from backend with .venv activated)

```powershell
# Incremental latest EOD import; do NOT rerun the 14-month backfill
python -m app.data.ingest_bhavcopy

# Only if NIFTY 500 benchmark history is not already imported
python -m app.data.benchmark_data --file "D:\MarketData\NIFTY_500_history.csv" --index-code NIFTY_500 --index-name "Nifty 500" --benchmark

# Rebuild indicators and all four strategy signal sets through latest stored EQ date
python -m app.screening.run --series EQ --benchmark NIFTY_500

# Start local API/dashboard
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/dashboard/`. The composite screen is also available at
`GET /api/v1/screener?series=EQ&limit=200`. The default minimum turnover is a
configurable ₹2 crore proxy (`20-session average volume × latest close`); reduce it
if the initial universe is too restrictive. This is a proxy, not exact traded turnover.

### What is intentionally optional for first screening

- Screener.in fundamentals: technical screen works without them; CAN SLIM component
  stays unknown until a valid CSV is imported with true public announcement dates.
- Sector mapping/index histories: sector-strength component stays unknown until loaded.
- IPO metadata: IPO cohort screens need listing dates and board data, but are not needed
  for the established-stock technical screen.
- Corporate-action adjustment: deferred for latest-data screening as requested. This
  can still distort 200/252-session indicators for a symbol that had a split, bonus,
  consolidation or similar event inside the lookback. Such names should be reviewed
  or excluded until adjusted data is available.

### Backtest friction assumption

Backtests now default to 0.5% total all-in cost per completed round trip (buy + sell),
charged as 0.25% on entry and 0.25% on exit. This is a conservative configurable
assumption, not a broker fee calculation. Change `backtesting.round_trip_cost_pct`
in `config/defaults.yaml` or pass `round_trip_cost_pct` to the backtest API. Do not
add the old brokerage/slippage assumptions on top of this percentage.

## NSE index constituents and universe snapshots

`nselib` adapter now imports the current NSE EQ equity list and current constituents for broad-market and sectoral indices into `nse_universe_*` tables. It is snapshot-based and append-only across dates. Sector rotation can be computed from equal-weighted constituent returns and constituent breadth without requiring sector-index OHLCV imports. Sectoral index membership is not a full, exclusive company-industry master; full NSE four-tier company classification remains a separate source/import task if required.
