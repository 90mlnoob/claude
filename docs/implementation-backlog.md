# Implementation Backlog

## Phase 1 — Research and architecture (this delivery)
- [x] Freeze operating configuration and product boundaries.
- [x] Define modular monolith and module contracts.
- [x] Define initial database entities.
- [x] Define strategy and scoring hypotheses.
- [x] Define data governance and validation requirements.
- [x] Create local FastAPI foundation and risk-sizing primitive.
- [ ] Inspect and integrate with the user's GitHub repository (requires authenticated GitHub connection).

## Phase 2 — Data foundation
- [ ] Decide production provider after licensing/coverage review (community adapter is prototype only).
- [x] Implement NSE CM MII security-master CSV/GZIP importer (live import pending operator run).
- [x] Design additive, effective-dated security/listing/event schema (migration 002); importer and historical mapping remain pending.
- [x] Implement initial NSE CM EOD bhavcopy adapter for legacy + UDiFF formats and daily-bar normalization.
- [ ] Implement SME bhavcopy adapter and segment classification.
- [x] Define separate storage for symbol history, security status, trading restrictions, corporate actions and adjusted OHLCV.
- [ ] Implement corporate-action adjustment pipeline and raw/adjusted separation (events remain REVIEW_REQUIRED).
- [x] Add SQL benchmark-index OHLCV storage and normalized index-history CSV importer.
- [ ] Automate official NSE index-history acquisition and add historical sector membership / sector index ingestion.
- [x] Add point-in-time quarterly fundamentals storage and CSV importer (migration 006); live provider data still pending.
- [x] Add ingestion audit, idempotent SQL session replacement, checksums and data-quality OHLCV validation.
- Acceptance: replay a sample historical period and prove stable, duplicate-free normalized bars with source lineage.

## Phase 3 — Deterministic trading intelligence
- [x] Deterministic technical indicators and SQL feature snapshots (migration 004; local MySQL execution pending).
- [x] Minervini Trend Template (eight explainable conditions; SQL persistence; migration 005).
- [x] Weinstein weekly stage classifier (Stage 1-4, TRANSITION, NOT_EVALUABLE; SQL persistence; migration 005).
- [x] TraderLion-style RS leadership screen (80th percentile default, improving 20-session rank, positive 63/126/252-day relative performance).
- [x] Conservative VCP setup/breakout approximation with shrinking 10-session ranges, volume dry-up, prior-20-session pivot and breakout-volume confirmation.
- [x] Relative strength series (63/126/252), weighted composite and cross-sectional percentile ranks (benchmark import and local calculation pending).
- [ ] RS 52-week/all-time high events.
- [x] CAN SLIM-inspired growth/leadership/ownership evaluator with reported-date cutoffs and unknown handling.
- [x] Market breadth/regime classifier and sector-index rotation API; sector history imports remain pending.
- [ ] VCP swing/contraction detector with no look-ahead pivot confirmation.
- [ ] Composite scoring, hard gates and reason codes.
- Acceptance: fixtures cover each boundary condition; same data/config/code yields identical results.

## Phase 4 — Trade and portfolio
- [x] Manual trade planner with whole-share sizing, cash cap, R-multiple and guardrail reason codes.
- [x] ATR-based initial-stop and target model in daily-bar backtester; manual plan accepts explicit stop/target.
- [x] Portfolio heat, sector exposure and turnover participation checks in manual trade planner.
- [ ] Manual position/trade CRUD and immutable journal events.
- [x] IPO listing cohort endpoint with mainboard/SME labels and minimum-history flags; IPO-specific strategy still pending.
- Acceptance: all plans explain trigger, invalidation, risk budget and quantity; no order placement exists.

## Phase 5 — Backtesting
- [ ] Point-in-time universe and fundamentals.
- [x] Next-session-open backtest fill model with configurable brokerage/slippage/sell-cost assumptions; full statutory fee schedule still pending.
- [ ] Delisted/survivorship controls where source data permits.
- [ ] Walk-forward and out-of-sample evaluation.
- [ ] Compare component strategies, combined model and optional/mandatory VCP.
- Acceptance: reproducible report with assumptions and no fabricated metrics.

## Phase 6 — Frontend
- [x] Responsive local market overview, breadth/regime and data-freshness panels.
- [ ] Ranked stock screener and filters.
- [ ] Stock detail chart with MA, RS, volume, VCP and pivots.
- [x] Manual trade planner UI and API; manual portfolio/journal CRUD still pending.
- [x] IPO listing API; dedicated IPO UI and trade journal remain pending.

## Phase 7 — Local deployment and operations
- [ ] Docker Compose and local secrets template.
- [ ] Database migrations and backups.
- [ ] Scheduler and holiday calendar.
- [ ] Logs, health checks and data-freshness alerts.
- [ ] Authentication before binding beyond localhost.

## Phase 8 — Controlled improvement
- [ ] Signal outcome attribution.
- [ ] False-positive/missed-opportunity review.
- [ ] Versioned weight calibration only with walk-forward evidence.

## Security master importer (initial implementation)

- [x] Parse NSE CM MII security CSV/GZIP and current tradable-equity CSV headers.
- [x] Preserve all source rows and SHA-256 provenance.
- [x] Upsert security identity by ISIN and effective-dated NSE CM listing by symbol/series.
- [x] Detect likely ticker changes from successive same-ISIN snapshots.
- [x] Map existing OHLCV by symbol/series/effective period without modifying price rows.
- [ ] Import official historical Changes in Symbols and Changes in Company Names files.
- [ ] Import historical GSM/ASM/surveillance files into effective-dated status/restriction tables.
- [ ] Reconcile unmatched historical bars and verify every mapping against point-in-time sources.
- [ ] Add importer integration tests against a disposable MySQL 8.0 database.


## Reference-data ingestion delivery (code complete; local execution pending)

- [x] Add migration 003 for reference import runs and raw source rows.
- [x] Add normalized CSV/GZIP/ZIP parser for corporate actions, surveillance, symbol changes and trading calendar.
- [x] Preserve raw source rows and import hashes; skip identical completed files.
- [x] Store surveillance/status and restrictions per listing and effective period.
- [x] Close prior same-listing surveillance periods when a later event is imported; do not alter other listings.
- [x] Add symbol-change reconciliation that preserves old/new listing versions by ISIN.
- [x] Add conservative historical OHLCV-to-listing reconciliation (exact ISIN first; unique symbol/series fallback only).
- [x] Add SQL-only data-quality report and Workbench quality-check queries.
- [x] Add canonical CSV templates and operator runbook.
- [ ] Apply migration 003 and execute security master/reference-data importers against operator's MySQL database.
- [ ] Validate real NSE source layouts against downloaded source samples; add source-specific normalizers where required.
- [ ] Add disposable-MySQL integration tests and corporate-action adjustment validation.


## Technical indicator engine delivery

- [x] Additive MySQL migration 004 for index history, benchmark import audit and indicator snapshots.
- [x] Add normalized NSE index-history CSV importer with OHLC validation and source-row retention.
- [x] Implement SMA 20/50/100/150/200, weekly 30-week SMA and four-week slope, RSI(14), MACD(12/26/9), ATR(14), 252-session high/low, 20-session volume average/ratio.
- [x] Implement benchmark-relative 63/126/252-session returns, 20/30/50 weighted composite and date-wise RS percentiles.
- [x] Add point-in-time SQL calculation CLI, run audit, range rebuild and SQL API read endpoint.
- [x] Add unit/integration tests for indicator warm-ups, RS, percentile ties, SQL persistence and benchmark import.
- [ ] Apply migration 004 and import NIFTY_500 history into the operator's MySQL instance.
- [ ] Run indicator calculation against the full local 14-month EQ history and inspect NULL coverage / outliers.
- [ ] Implement validated split/bonus/consolidation adjusted price basis before production strategy/backtest use.
- [x] Implement Minervini/Weinstein strategy modules using the stored snapshots (local MySQL migration and calculation pending).


## Minervini and Weinstein strategy delivery

- [x] Add eight-condition Minervini Trend Template evaluator with explicit UNKNOWN handling.
- [x] Add conservative Weinstein Stage 1-4 / TRANSITION classifier with exposed thresholds.
- [x] Add strategy-run audit and point-in-time signal persistence (migration 005).
- [x] Add SQL-only CLI, API read endpoint, documentation and runbook.
- [x] Add pure evaluator and SQLite persistence/API tests.
- [ ] Apply migration 005 and run strategy calculations against the operator's MySQL indicator snapshots.
- [ ] Review signal distributions and individual condition reasons; validate stage labels against charts.
- [ ] Complete corporate-action-adjusted prices and point-in-time security universe before relying on these signals for backtesting or trading.

## TraderLion RS and VCP delivery

- [x] Add point-in-time TraderLion-style RS leadership evaluator and API alias.
- [x] Add VCP evaluator that uses only bars through the signal date; current-session high is excluded from the pivot.
- [x] Integrate both into `strategy_runs` / `strategy_signals` without a schema change (migration 005 remains the required persistence migration).
- [x] Add synthetic evaluator and strategy-persistence tests.
- [ ] Run all four strategies against the operator's MySQL database after confirming migration 005 and indicator snapshots.
- [ ] Validate VCP thresholds and RS cutoffs with walk-forward research; current thresholds are hypotheses, not optimized parameters.


## Research analytics, portfolio and dashboard delivery

- [x] Additive migration 006 for point-in-time quarterly fundamentals and persisted backtest run metadata.
- [x] Add CSV importer keyed by symbol, fiscal period and public reported date.
- [x] Add CAN SLIM-inspired evaluator with minimum coverage and explicit unknown conditions.
- [x] Add daily market breadth and risk-on/mixed/risk-off classifier from stored EQ snapshots.
- [x] Add sector-index relative performance ranking; index history ingestion is operator/provider-dependent.
- [x] Add effective-dated IPO/listing cohort endpoint with insufficient-history flags.
- [x] Add cash-capped trade sizing, portfolio heat, sector exposure, liquidity participation and reward/risk warnings.
- [x] Add next-session-open daily-bar backtester with stop-first same-bar resolution, costs/slippage parameters, drawdown, win rate and profit factor.
- [x] Persist backtest run assumptions and headline metrics.
- [x] Add morning-report and EOD freshness endpoints.
- [x] Add responsive same-origin local dashboard with strategy leaders, sector rotation, trade planner and backtest runner.
- [ ] Add point-in-time constituent reconstruction, adjusted prices, delisted security history and survivorship-safe backtest universe.
- [ ] Add walk-forward and out-of-sample parameter validation, benchmark comparisons and robustness tests.
- [ ] Add full current NSE statutory/broker cost model, circuit-limit and partial-fill simulation.
- [ ] Add provider-specific sector-index and fundamentals integrations after licensing review.
- [ ] Add manual position CRUD, immutable journal, alerting and scheduler.
- [ ] Run migration 006 and all new endpoints against the operator's MySQL instance.
