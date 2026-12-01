# Strategy Specification — Version 0.1 (Research Hypotheses)

This document defines implementable, testable starting rules. It is not a claim that these rules reproduce every nuance of the named traders' discretionary methods. Thresholds must be configurable and validated out of sample.

## 1. Shared conventions

- Long-only NSE cash equity in v1.
- Use split/bonus-adjusted OHLCV for price-return indicators; retain raw prices separately for audit and trade-price context.
- Never mix adjusted close with unadjusted high/low/volume in one calculation.
- All signals use information available by the signal timestamp. A signal based on a completed daily candle is timestamped after that session's data is validated.
- Use exchange session calendars, not calendar-day offsets, for trading lookbacks.
- `PASS`, `FAIL`, `UNKNOWN` are separate states.

## 2. Minervini-inspired Trend Template

Compute SMA50, SMA150, SMA200 from adjusted daily closes. Evaluate the eight requested conditions separately:
1. close > SMA150;
2. close > SMA200;
3. SMA150 > SMA200;
4. SMA200 rising over configurable lookback (initially 20 sessions; require positive slope and positive net change);
5. SMA50 > SMA150 and SMA200;
6. close > SMA50;
7. close at least 25% above trailing 252-session low;
8. close no more than 25% below trailing 252-session high.

Return condition booleans, missing-history flags, and count/8. A weighted 0–100 score may be derived, but do not imply that eight binary checks capture the full SEPA process. Minimum history is 200 sessions; otherwise return `UNKNOWN` for the affected conditions.

## 3. Weinstein-inspired Stage Analysis

Resample adjusted daily closes into weekly closes (last valid session close per exchange week). Calculate 30-week simple moving average and slope over a configurable four-week interval. Stage 2 requires price above a rising 30-week average, improving relative strength and evidence of a breakout from a prior base. Stage 1/3/4 classification requires additional structure and should initially be probabilistic/rule-based with confidence and evidence, not falsely precise. Document exact thresholds in code/config and test boundary cases.

## 4. CAN SLIM-inspired fundamentals

Use point-in-time quarterly and annual financial metrics. C: latest comparable quarterly EPS growth and revenue growth. A: multi-year annual EPS growth. N: separately sourced catalyst/event flag; never infer a new product from price action. S: float/outstanding shares plus volume/turnover behavior where licensed/reliable. L: cross-sectional RS percentile. I: institutional ownership/sponsorship only if source coverage and publication dates are available. M: market regime assessment.

Each letter returns score, status, coverage and source timestamp. Missing I or N data is `UNKNOWN`, not fabricated. Use consolidated financials by default where consistently available; retain standalone/consolidated designation.

## 5. Relative strength

For periods 63/126/252 sessions, calculate stock total-return ratio versus Nifty 500 and assigned sector benchmark using aligned sessions and adjusted prices. Build a weighted composite return differential, then percentile-rank across the eligible point-in-time universe. Keep benchmark-relative performance and percentile rank as distinct outputs.

RS line = stock adjusted close / benchmark adjusted close (and separately stock / sector index). Detect rolling 252-session RS highs and all-available-history highs. Emit event classes: `RS_LEADING_PRICE`, `RS_CONFIRMING_PRICE`, `RS_HIGH_DURING_CONSOLIDATION`, `RS_DIVERGENCE_WEAKENING`. These are descriptive features; predictive value must be evaluated by event-study and walk-forward tests.

## 6. VCP detector

Use a staged algorithm:
1. Confirm a configurable prior uptrend.
2. Identify pivot/swing highs and lows with a documented peak/trough method (e.g. prominence and minimum spacing; avoid future leakage by only confirming pivots after the required right-side bars have elapsed).
3. Group alternating peak-to-trough pullbacks into candidate contractions.
4. Measure contraction depth, duration, ATR percentage, true-range compression and volume ratio.
5. Require successive contractions to shrink within tolerances; do not force a VCP label if swing structure is ambiguous.
6. Define pivot as the highest relevant resistance in the base; calculate distance to pivot.
7. Breakout confirmation requires close above pivot plus configurable buffer and relative volume confirmation. The signal is only available after close; next-session execution simulation must account for gaps/slippage.

Output contractions, depths, duration, pivot, distance, ATR contraction, volume dry-up, tightness, breakout status, confidence and reason codes. VCP is optional by default and is a setup-quality/entry-timing feature. Compare optional vs mandatory VCP in backtests.

## 7. Market regime and sector rotation

Calculate index trend (50/150/200 DMA), breadth (% constituents above each average), new 52-week highs/lows, advance/decline, and accumulation/distribution proxies where data quality supports them. Sector leadership uses 1/3/6-month relative performance, RS percentile, trend and breadth. Define states `LEADING`, `IMPROVING`, `WEAKENING`, `LAGGING`; require consecutive observations or hysteresis to avoid noisy state flips.

## 8. Composite score (initial hypothesis)

| Component | Weight |
|---|---:|
| Market condition | 10 |
| Sector strength | 10 |
| Trend Template | 15 |
| Relative strength | 20 |
| CAN SLIM fundamentals | 15 |
| Price/volume | 10 |
| VCP/base quality | 15 |
| Risk/reward quality | 5 |
| Total | 100 |

Hard gates run first. Missing-data handling uses coverage-aware normalization and must expose coverage percentage; if core inputs are missing, candidate status becomes `INSUFFICIENT_DATA`. Do not use score bands as buy recommendations. Initial labels: 85+ highest priority; 75–84 strong; 65–74 watchlist; below 65 not actionable. These labels are research triage only.

## 9. Trade plan

For each setup, return trigger/range, stop/invalidation, per-share risk, risk budget, quantity, capital required, targets/scenarios and conditions that cancel the plan. Entry must be based on a defined setup, not merely score. If extended beyond a configurable pivot extension, label `EXTENDED_WAIT`. A planned stop is not guaranteed execution; include gap, slippage, circuit and liquidity caveats.

## 10. Backtest acceptance

No strategy is called validated until point-in-time universe/fundamentals are used where available, delisted stocks are represented where possible, signals are generated without look-ahead, fills occur no earlier than the next tradable session, corporate actions are handled, and realistic brokerage/taxes/charges/slippage are applied. Report in-sample and out-of-sample metrics, walk-forward stability and performance by regime/sector/market-cap bucket. Preserve all parameter versions.
