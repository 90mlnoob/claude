# Minervini and Weinstein strategy engines

## Scope

This delivery implements four independent, deterministic evaluators. They do not
download data, calculate indicators, place orders, or read local CSV files. MySQL
remains the source of truth. Minervini, Weinstein and TraderLion-style RS consume
`technical_indicator_snapshots`; VCP additionally streams `daily_ohlcv` to inspect
trailing price/volume contractions.

- `MINERVINI_TREND_TEMPLATE`: eight-condition trend-template screen.
- `WEINSTEIN_STAGE_ANALYSIS`: conservative four-stage classification with explicit
  `TRANSITION` and `NOT_EVALUABLE` states.
- `TRADERLION_RS_LEADERSHIP`: cross-sectional RS leadership screen.
- `VCP_BREAKOUT`: a conservative, rule-based VCP setup and breakout approximation.

The strategies are persisted separately in `strategy_signals`; execution/audit
metadata is stored in `strategy_runs`. Re-running the same date range upserts the
same signal keys and does not duplicate records.

## Minervini Trend Template

The first version evaluates these eight conditions for each security/date:

1. Close is above SMA150 and SMA200.
2. SMA150 is above SMA200.
3. Current SMA200 is above its value 20 trading sessions earlier.
4. SMA50 is above SMA150 and SMA200.
5. Close is above SMA50.
6. Price is at least 25% above the 252-session low.
7. Price is no more than 25% below the 252-session high.
8. Relative-strength percentile is at least 70.

The thresholds are loaded from `config/defaults.yaml` (or `IMI_CONFIG_FILE`) and match the initial project configuration. The RS percentile is
cross-sectional within the available EQ universe on the same signal date. If RS,
52-week range, moving-average or lagged SMA200 data is missing, that condition is
`UNKNOWN`; it is never converted to zero. Overall status is `NOT_EVALUABLE` if any
required condition is unknown, otherwise `PASS` only if all eight pass and `FAIL`
if one or more fail. The score is the percentage of the eight conditions that pass;
it is a diagnostic score, not a probability of success.

The 20-session SMA200 comparison is taken from the 20th earlier stored trading
snapshot for the same symbol/series. No future observation is used.

## Weinstein stage classification

Inputs are the stored 30-week SMA, its four-week percentage slope, close, 52-week
high distance, and weekly history count. The first-version rules are deliberately
visible and configurable in `config/defaults.yaml` (or `IMI_CONFIG_FILE`):

- `STAGE_2`: four-week 30-week-MA slope >= +1.0% and close above the 30-week MA.
- `STAGE_4`: slope <= -1.0% and close below the 30-week MA.
- Flat slope (absolute slope < 1.0%) and price within +/-3.0% of the MA:
  - `STAGE_1` when price is at least 20% below its 52-week high;
  - otherwise `STAGE_3`.
- Conflicting price/slope conditions are `TRANSITION` rather than forced into a
  stage.
- Fewer than 34 weekly observations or missing required values is
  `NOT_EVALUABLE`.

Stage 1 vs Stage 3 is context-sensitive in classical Weinstein analysis. The
52-week-high-distance split above is a transparent first-pass heuristic, not a
complete manual chart interpretation. The result exposes the inputs and reasons
so it can be reviewed. The 30-week SMA in the current indicator engine is a
week-to-date/provisional weekly close; stage labels can therefore change before
that week completes. Treat the classification as provisional during the week.

## Persistence and API

Migration: `backend/sql/005_strategy_engines.sql`

- `strategy_runs`: one audit row per strategy execution.
- `strategy_signals`: one current result per `(signal_date, symbol, series,
  strategy_code)` with JSON condition details, explanation, score/stage, run ID,
  and calculation version.

The API endpoint is:

`GET /api/v1/strategies/{strategy_code}/signals?series=EQ&as_of=YYYY-MM-DD&status=PASS&limit=200`

Accepted aliases are `MINERVINI`, `WEINSTEIN`, `TRADERLION_RS` and `VCP`; full
strategy codes are also accepted. It returns the latest available signal date on
or before `as_of`.

## Running

From `backend` with the project's Python 3.13 virtual environment active:

```powershell
# Evaluate all four strategies over stored EQ history through the given date
python -m app.strategies.compute --series EQ --end 2026-11-17

# Recompute a limited range; earlier SQL snapshots remain available for warm-up
python -m app.strategies.compute --series EQ --start 2026-01-01 --end 2026-11-17

# Run only one strategy
python -m app.strategies.compute --series EQ --strategies MINERVINI --end 2026-11-17
```

Indicator snapshots must already have been calculated for the desired range.
The VCP evaluator streams `daily_ohlcv` in symbol/date order and keeps only one
symbol's bars in memory at a time. The other three evaluators use the stored
indicator snapshots. All signal calculations use data available on or before the
signal date; no future bar is used to confirm a pivot.

## TraderLion-style relative-strength leadership

This is an explainable approximation, not a proprietary TraderLion RS rating. A
security passes when all configured conditions hold:

1. Cross-sectional RS percentile is at least 80 by default.
2. Current RS percentile is at least its value 20 trading sessions earlier.
3. 63-, 126- and 252-session relative performance versus the selected benchmark
   are all positive (configurable).

The rank comparison is point-in-time and same-symbol/same-series. A missing rank,
lagged rank or relative-performance period produces `NOT_EVALUABLE`. It does not
calculate an RS-line 52-week/all-time high because the current indicator schema
stores period relative performance and percentile, not a daily RS-line series.

## VCP setup and breakout approximation

`VCP_BREAKOUT` is a deliberately conservative mechanical screen, not a substitute
for manual chart interpretation. It uses the latest bar and preceding history only:

- At least two and up to five consecutive, non-overlapping 10-session windows are
  measured by high-to-low range percentage; each newer window must be narrower.
- Average volume in the latest 10 completed sessions must be no more than 70% of
  the average in the preceding 50 sessions.
- A `SETUP` requires the close to be within +/-5% of the prior 20-session high.
- A `BREAKOUT` requires the close above that prior 20-session high and volume at
  least 1.5x the average of the prior 20 sessions.
- The current session's high is excluded from the pivot calculation. Current
  session volume is excluded from the dry-up reference; it is used only for
  breakout confirmation.

The defaults are in `config/defaults.yaml`. The engine requires at least 71 bars
with current defaults. `NOT_EVALUABLE` means the history or required fields are
insufficient; `NO_SETUP` means the measured criteria did not align. These
thresholds are hypotheses to validate through walk-forward backtesting, not
optimized or profitable parameters.

## Validation queries

```sql
SELECT * FROM strategy_runs ORDER BY id DESC LIMIT 10;

SELECT strategy_code, signal_date, status, COUNT(*) AS securities
FROM strategy_signals
WHERE series = 'EQ'
GROUP BY strategy_code, signal_date, status
ORDER BY signal_date DESC, strategy_code, status;

SELECT signal_date, symbol, status, score, explanation, conditions_json
FROM strategy_signals
WHERE strategy_code = 'MINERVINI_TREND_TEMPLATE'
  AND signal_date = (SELECT MAX(signal_date) FROM strategy_signals
                     WHERE strategy_code = 'MINERVINI_TREND_TEMPLATE' AND series = 'EQ')
  AND status = 'PASS'
ORDER BY score DESC, symbol;

SELECT signal_date, symbol, stage, score, explanation
FROM strategy_signals
WHERE strategy_code = 'WEINSTEIN_STAGE_ANALYSIS'
  AND signal_date = (SELECT MAX(signal_date) FROM strategy_signals
                     WHERE strategy_code = 'WEINSTEIN_STAGE_ANALYSIS' AND series = 'EQ')
ORDER BY score DESC, symbol;
```

## Important limitations before using signals

1. The current technical indicators use raw prices (`price_basis=RAW`). Splits,
   bonuses and consolidations can distort historical moving averages and 52-week
   ranges. The adjusted-price engine is not yet validated. Do not use affected
   securities as actionable candidates until corporate-action history and adjusted
   prices have been reconciled.
2. The initial universe is the available EQ series in `technical_indicator_snapshots`.
   Security-master, historical listing and surveillance reconciliation must be
   completed before claiming a fully point-in-time investable universe.
3. No fundamental CAN SLIM filters, market-regime hard gates, sector-relative
   filters, liquidity gates, portfolio constraints, or backtest execution model
   are included in these strategy modules yet. VCP breakout detection is not an
   order-entry or execution simulation.
4. A passing screen is not a buy recommendation. Manual chart review, data-quality
   checks, trade planning, and subsequent backtesting remain necessary. No broker
   order execution is implemented.
