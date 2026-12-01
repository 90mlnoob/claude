# Sector Rotation and Sector Ranking Methodology

## Objective

Rank NSE sectoral indices by price leadership versus Nifty 500, confirm leadership using constituent breadth, and show whether relative strength is accelerating or fading.

## 1. Primary price series

When official NSE sector-index OHLCV is imported, that index series is the primary sector price signal. Its published index methodology determines constituent weights (often free-float market-cap weighted). We do not reconstruct or guess those weights.

If official sector-index OHLCV is unavailable, the engine falls back to the equal-weighted average return of available sector constituents. This is explicitly labelled `EQUAL_WEIGHTED_CONSTITUENT_PROXY`; it is not presented as an official index return.

## 2. Relative-strength score

The engine calculates four non-overlapping 63-trading-session sector return periods and the corresponding Nifty 500 returns. It calculates sector excess return for each quarter and combines them as:

- Most recent 63 sessions: 40%
- Prior 63 sessions: 20%
- Third 63-session period: 20%
- Fourth 63-session period: 20%

This is inspired by William O'Neil's published 12-month Relative Strength weighting (40% latest quarter, 20% each prior quarter), adapted to sector-vs-benchmark returns. It is not MarketSmith's proprietary Industry Group Rank formula.

## 3. Sector score and rank

Sectors are ranked by a transparent composite:

`sector_score = 0.80 * relative_strength_percentile + 0.20 * constituent_breadth_score`

`constituent_breadth_score` is the average of the percentage of constituents above their 50-day and 200-day moving averages, using only constituents for which the relevant moving average is available.

The result includes:

- `rank`: 1 is strongest.
- `rs_rank` and `rs_percentile`.
- Four quarterly excess-return values.
- `pct_above_50dma` and `pct_above_200dma`.
- `ranking_source`: official index or equal-weighted constituent proxy.
- `sector_score` and ranking basis.

If Nifty 500 history is unavailable, the API does not mislabel absolute performance as relative strength; it falls back to absolute constituent performance and marks the ranking basis accordingly.

## 4. RRG-style rotation quadrant

Where official sector-index history and Nifty 500 history are both available, the engine samples weekly closes and calculates an RRG-style approximation:

- Relative strength series = 100 * sector index / Nifty 500.
- RS-Ratio = 100 * 13-week average of relative strength / 26-week average.
- RS-Momentum = 100 * current RS-Ratio / RS-Ratio four weeks earlier.

Quadrants:

- Leading: RS-Ratio >= 100 and RS-Momentum >= 100.
- Weakening: RS-Ratio >= 100 and RS-Momentum < 100.
- Lagging: RS-Ratio < 100 and RS-Momentum < 100.
- Improving: RS-Ratio < 100 and RS-Momentum >= 100.

This is an explainable in-house approximation, not the proprietary JdK RRG calculation or coefficients.

## 5. Interpretation

- Strong RS + broad breadth: strongest leadership confirmation.
- Strong RS + weak breadth: narrow leadership; inspect constituent concentration.
- Improving quadrant: relative trend may be turning up, but sector is not yet leading.
- Weakening quadrant: still outperforming over the longer trend, but momentum is fading.
- A one-period rank is descriptive, not a forecast or buy signal.

## 6. Data requirements and caveats

- Current NSE sectoral index membership snapshot from the NSE universe sync.
- Daily OHLCV for constituent EQ symbols.
- Nifty 500 index history for benchmark-relative returns.
- Official sector index OHLCV for the preferred market-cap-weighted price signal and RRG map.
- At least 253 daily observations for a full 12-month four-quarter comparison; shorter history produces partial/unavailable scores.
- Current membership snapshots are suitable for current rotation monitoring. Historical backtests require point-in-time membership snapshots.

MarketSmith's published Industry Group Rank is a proprietary group-ranking methodology; this project does not claim to reproduce it. The design borrows the transparent idea of ranking groups by multi-period price leadership and confirming it with breadth.
