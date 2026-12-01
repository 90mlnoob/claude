# Phase 1 — Final Architecture Specification

**Status:** Approved baseline for implementation  
**Configuration:** NSE cash equities; ₹10,00,000 starting capital; 1.00% planned risk per trade; local-first deployment; manual broker execution only.

## 1. Product boundaries

The product is a personal trading-research and portfolio decision-support application. It is not a broker, exchange, investment adviser or order-management system. It will not place, modify or cancel orders. Every proposed trade is a dated, explainable plan for a human to review.

Primary operating cycle (Asia/Kolkata):

1. Ingest official/licensed end-of-day files after they become available.
2. Validate session completeness, symbol mappings, corporate actions and data freshness.
3. Update daily/weekly features and point-in-time fundamentals.
4. Calculate market regime, breadth and sector leadership.
5. Run individual strategy modules and setup detectors.
6. Apply hard eligibility gates, calculate composite scores and trade plans.
7. Persist a versioned screening snapshot with input-data lineage.
8. Render the morning report from the latest completed snapshot.

A morning report must never imply that an EOD signal is an executable live quote. It must show the signal date, last available close and data age.

## 2. Architecture style

Use a modular monolith with explicit module interfaces. One repository and one deployable application initially; separate scheduled worker process from the API process when needed, but share the same Python package and database. This avoids distributed-systems overhead for a daily workload while allowing later extraction.

### Logical flow

`NSE/licensed files -> ingestion-only adapter -> raw payload + normalized OHLCV in MySQL 8.0 -> SQL repository -> feature store -> strategy modules -> eligibility/scoring -> trade planner -> MySQL 8.0 -> FastAPI -> responsive UI`

LLM integration is an optional sidecar that reads persisted, structured outputs. It cannot write or override signals, scores, stop levels, sizing or portfolio state.

## 3. Stack

- Python 3.13+ (required by the current PowerNSE adapter); FastAPI; Pydantic v2.
- Pandas/NumPy/SciPy for research and batch calculations; avoid TA-Lib as a mandatory dependency until needed.
- MySQL 8.0 as the system of record. SQLite may be used for isolated unit tests, not production history.
- APScheduler for a single-user local schedule initially. Jobs must be idempotent and record run status.
- Next.js + TypeScript for the web client in a later phase.
- TradingView Lightweight Charts for price/volume/RS visualization, subject to its applicable license.
- Docker Compose as an optional reproducible local environment; native Python run remains supported.

## 4. Core module contracts

### Data adapters

Adapters implement `fetch_instruments`, `fetch_daily_bars`, `fetch_corporate_actions`, `fetch_fundamentals` and `fetch_ipo_events`. Adapter outputs are normalized typed records. Each record includes source, retrieval time, effective date, currency, exchange, symbol, series and adjustment status.

No adapter may silently substitute a different symbol, stale record or adjusted series. Provider limitations are surfaced in data-quality metadata. Only ingestion adapters may access exchange/network sources. Every runtime market-data consumer reads from MySQL 8.0 through repositories; no CSV/network fallback is allowed.

### Feature layer

Pure functions calculate moving averages, ATR, rolling volatility, returns, volume ratios, relative-strength series, highs/lows and breadth. Functions accept explicit data frames/arrays and return values plus validity metadata. No network calls or database writes inside indicator functions.

### Strategy layer

Each strategy returns a `StrategyAssessment` with:
- strategy and version;
- as-of date;
- pass/fail/unknown status;
- numeric score and maximum score;
- individual rule results;
- evidence values;
- missing inputs;
- explanatory reason codes.

Unknown is distinct from fail. A strategy may not invent missing fundamentals or institutional ownership.

### Eligibility and scoring

Hard gates are evaluated before score bands. A high score cannot override invalid/stale prices, insufficient liquidity, unavailable stop reference, or unacceptable planned risk/reward. Missing component scores are handled by explicit coverage-aware normalization and shown in the output; never silently treated as a zero or a pass.

### Trade planner

Produces a candidate plan, not an order. Long-only cash equity is the initial mode. It calculates entry trigger/range, invalidation, stop, per-share risk, whole-share quantity, capital required, target scenarios and reward/risk. Quantity is capped by available capital, liquidity and portfolio limits. Gap/slippage risk is stated.

### Portfolio

Manual trade entry/import only. Position and journal changes are user-confirmed. Proposed trailing stops and exits are recommendations, not silent state changes.

## 5. Database model (initial normalized schema)

- `instrument`: exchange, symbol, ISIN, series, security name, segment, active dates, SME/mainboard flag.
- `instrument_alias`: provider symbol mappings with effective dates.
- `daily_bar`: instrument, session date, OHLC, volume, turnover, raw/adjusted flag, source id.
- `corporate_action`: instrument, action type, ex-date, record date, ratio/cash amount, source.
- `fundamental_period`: instrument, period end, publication timestamp, metric name/value/unit, consolidated/standalone, source.
- `index` and `index_daily_bar`: benchmark/sector index time series.
- `sector_membership`: instrument-to-sector mapping with effective dates.
- `ipo_event`: issue type, open/close/listing dates, price band, issue size, subscription observations, listing metadata.
- `data_source` and `ingestion_run`: source metadata, timestamps, row counts, validation status, checksums and errors.
- `feature_snapshot`: instrument/date/feature-set version and computed values.
- `strategy_assessment`: instrument/date/strategy/version/status/score/evidence JSON.
- `screening_run` and `screening_candidate`: run metadata, final eligibility, composite score, reason codes.
- `trade_plan`: candidate, entry/stop/targets, sizing inputs, status, generated timestamp and model version.
- `portfolio`, `position`, `trade`, `trade_event`, `trade_journal`: user-entered portfolio state and immutable event history.

Store raw vendor payloads only where the provider license permits. Prefer checksums and reproducible normalized records when raw retention is restricted.

## 6. Scheduling and idempotency

Jobs are keyed by exchange session date, job name and configuration version. Re-running the same ingestion or screening job must not duplicate bars or snapshots. A screening run is immutable after completion; a corrected source file creates a new run/version.

Proposed schedule (configurable):
- EOD ingestion: after official files are published; do not assume a fixed release minute.
- Screening: only after all required data passes validation.
- Morning digest: before market open, generated from the latest completed EOD snapshot.

Holiday calendar and special sessions must be exchange-calendar driven, not weekday-only.

## 7. Security and privacy

Local-only initially. Bind the API to localhost by default. No public exposure without authentication, TLS, secure secrets, database backups and firewall configuration. `.env`, database files, licensed data and personal portfolio exports are excluded from Git. Do not store broker passwords or API trading credentials because there is no order execution.

## 8. Non-functional requirements

- Reproducibility: same input data + same config + same code version => same signal output.
- Explainability: every pass/fail/unknown and score contribution traceable to evidence.
- Freshness: stale data blocks an actionable label.
- Auditability: immutable run metadata and versioned strategy/config.
- Resilience: LLM outage does not affect screening.
- Testability: strategy logic is pure and has fixture-driven tests.
- Performance: daily scan of the supported NSE universe should complete locally within a practical batch window; benchmark before optimizing.

## 9. Initial risk profile

Starting capital: ₹1,000,000. Planned risk per trade: 1.00%, or ₹10,000 before costs and slippage. This is a user-selected planning parameter, not a guarantee or recommendation. Portfolio heat, sector concentration, maximum positions and liquidity caps remain configurable provisional guardrails. The position-sizing function rounds down to whole shares and must never exceed the calculated risk budget based on the entered stop distance.

## 10. Explicitly deferred

- Broker integration and automatic orders.
- Intraday/tick data.
- Public multi-user SaaS hosting.
- Paid LLM-based daily signal generation.
- Redis, Kafka, Kubernetes and microservices.
- Automated parameter optimization without walk-forward validation.


## 11. Effective-dated security identity extension

The initial market-data schema is extended additively by migration 002. Durable
security identity, exchange listing/series, ticker history, status, surveillance
restrictions, per-session overrides, corporate actions and exchange calendar are
stored in separate effective-dated tables. Existing `daily_ohlcv` rows are not
rewritten; `daily_ohlcv_listing_map` provides a separately reconciled bridge to a
listing identity. Raw bars remain immutable and adjusted bars are stored in
`adjusted_ohlcv` with an explicit adjustment basis and algorithm version. See
`docs/security-master-data-model.md`.
