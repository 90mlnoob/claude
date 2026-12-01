"""Deterministic, point-in-time technical indicator calculations.

All functions consume bars ordered oldest-to-newest. No future observations are
used. Values are floats internally and converted to DECIMAL at persistence time.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date
from statistics import fmean
from typing import Any, Iterable


def _sma(values: list[float], window: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if window <= 0:
        raise ValueError("window must be positive")
    running = 0.0
    for index, value in enumerate(values):
        running += value
        if index >= window:
            running -= values[index - window]
        if index + 1 >= window:
            result[index] = running / window
    return result


def _ema(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if period <= 0:
        raise ValueError("period must be positive")
    if len(values) < period:
        return result
    seed_index = period - 1
    current = fmean(values[:period])
    result[seed_index] = current
    alpha = 2.0 / (period + 1.0)
    for index in range(period, len(values)):
        current = values[index] * alpha + current * (1.0 - alpha)
        result[index] = current
    return result


def _rsi_wilder(closes: list[float], period: int = 14) -> list[float | None]:
    result: list[float | None] = [None] * len(closes)
    if len(closes) <= period:
        return result
    gains: list[float] = []
    losses: list[float] = []
    for index in range(1, period + 1):
        change = closes[index] - closes[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = fmean(gains)
    avg_loss = fmean(losses)

    def value(gain: float, loss: float) -> float:
        if loss == 0:
            return 50.0 if gain == 0 else 100.0
        if gain == 0:
            return 0.0
        rs = gain / loss
        return 100.0 - (100.0 / (1.0 + rs))

    result[period] = value(avg_gain, avg_loss)
    for index in range(period + 1, len(closes)):
        change = closes[index] - closes[index - 1]
        gain = max(change, 0.0)
        loss = max(-change, 0.0)
        avg_gain = ((avg_gain * (period - 1)) + gain) / period
        avg_loss = ((avg_loss * (period - 1)) + loss) / period
        result[index] = value(avg_gain, avg_loss)
    return result


def _atr_wilder(
    highs: list[float], lows: list[float], closes: list[float], period: int = 14
) -> list[float | None]:
    result: list[float | None] = [None] * len(closes)
    if len(closes) < period:
        return result
    true_ranges: list[float] = []
    for index, (high, low) in enumerate(zip(highs, lows, strict=True)):
        if index == 0:
            true_ranges.append(high - low)
        else:
            previous_close = closes[index - 1]
            true_ranges.append(max(high - low, abs(high - previous_close), abs(low - previous_close)))
    if len(true_ranges) < period:
        return result
    current = fmean(true_ranges[:period])
    result[period - 1] = current
    for index in range(period, len(true_ranges)):
        current = ((current * (period - 1)) + true_ranges[index]) / period
        result[index] = current
    return result


def _weekly_features(dates: list[date], closes: list[float], window: int = 30) -> tuple[list[float | None], list[float | None]]:
    """Weekly close-based SMA; current week is a provisional week-to-date close."""
    averages: list[float | None] = []
    slopes: list[float | None] = []
    weekly_closes: list[float] = []
    current_week: tuple[int, int] | None = None
    for trade_date, close in zip(dates, closes, strict=True):
        week_key = trade_date.isocalendar()[:2]
        if week_key == current_week:
            weekly_closes[-1] = close
        else:
            weekly_closes.append(close)
            current_week = week_key
        current_sma = fmean(weekly_closes[-window:]) if len(weekly_closes) >= window else None
        averages.append(current_sma)
        if current_sma is not None and len(weekly_closes) >= window + 4:
            prior_sma = fmean(weekly_closes[-(window + 4):-4])
            slopes.append(((current_sma / prior_sma) - 1.0) * 100.0 if prior_sma else None)
        else:
            slopes.append(None)
    return averages, slopes


def _benchmark_return_map(
    benchmark_bars: Iterable[dict[str, Any]], periods: tuple[int, ...]
) -> tuple[list[date], list[float], dict[date, int]]:
    ordered = sorted(benchmark_bars, key=lambda row: row["trade_date"])
    dates = [row["trade_date"] for row in ordered]
    closes = [float(row["close"]) for row in ordered]
    return dates, closes, {trade_date: index for index, trade_date in enumerate(dates)}


def _relative_strength(
    trade_date: date,
    stock_close: float,
    stock_dates: list[date],
    stock_closes: list[float],
    benchmark_dates: list[date],
    benchmark_closes: list[float],
    benchmark_date_index: dict[date, int],
    period: int,
    max_staleness_days: int = 7,
) -> float | None:
    benchmark_index = benchmark_date_index.get(trade_date)
    if benchmark_index is None or benchmark_index < period:
        return None
    benchmark_start_date = benchmark_dates[benchmark_index - period]
    stock_start_index = bisect_right(stock_dates, benchmark_start_date) - 1
    if stock_start_index < 0:
        return None
    if (benchmark_start_date - stock_dates[stock_start_index]).days > max_staleness_days:
        return None
    stock_start = stock_closes[stock_start_index]
    benchmark_start = benchmark_closes[benchmark_index - period]
    benchmark_end = benchmark_closes[benchmark_index]
    if stock_start <= 0 or benchmark_start <= 0 or benchmark_end <= 0:
        return None
    stock_return = stock_close / stock_start
    benchmark_return = benchmark_end / benchmark_start
    return ((stock_return / benchmark_return) - 1.0) * 100.0


def calculate_symbol_indicators(
    bars: list[dict[str, Any]],
    benchmark_bars: Iterable[dict[str, Any]] = (),
    *,
    rs_periods: tuple[int, ...] = (63, 126, 252),
    benchmark_code: str | None = "NIFTY_500",
) -> list[dict[str, Any]]:
    """Calculate all supported indicators for one symbol/series history."""
    if not bars:
        return []
    bars = sorted(bars, key=lambda row: row["trade_date"])
    dates = [row["trade_date"] for row in bars]
    opens = [float(row["open"]) for row in bars]
    highs = [float(row["high"]) for row in bars]
    lows = [float(row["low"]) for row in bars]
    closes = [float(row["close"]) for row in bars]
    volumes = [float(row["volume"]) for row in bars]

    sma_values = {period: _sma(closes, period) for period in (20, 50, 100, 150, 200)}
    rsi = _rsi_wilder(closes, 14)
    atr = _atr_wilder(highs, lows, closes, 14)
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd_line: list[float | None] = [
        (a - b) if a is not None and b is not None else None
        for a, b in zip(ema12, ema26, strict=True)
    ]
    valid_macd = [value for value in macd_line if value is not None]
    signal_values = _ema(valid_macd, 9)
    macd_signal: list[float | None] = [None] * len(bars)
    signal_offset = len(bars) - len(valid_macd)
    for index, value in enumerate(signal_values):
        macd_signal[signal_offset + index] = value
    macd_hist = [
        (line - signal) if line is not None and signal is not None else None
        for line, signal in zip(macd_line, macd_signal, strict=True)
    ]
    weekly_sma30, weekly_slope4 = _weekly_features(dates, closes, 30)
    weekly_counts: list[int] = []
    previous_week: tuple[int, int] | None = None
    week_count = 0
    for trade_date in dates:
        week_key = trade_date.isocalendar()[:2]
        if week_key != previous_week:
            week_count += 1
            previous_week = week_key
        weekly_counts.append(week_count)
    avg_volume20 = _sma(volumes, 20)

    rolling_high52: list[float | None] = [None] * len(bars)
    rolling_low52: list[float | None] = [None] * len(bars)
    for index in range(251, len(bars)):
        rolling_high52[index] = max(highs[index - 251:index + 1])
        rolling_low52[index] = min(lows[index - 251:index + 1])

    bench_dates, bench_closes, bench_date_index = _benchmark_return_map(benchmark_bars, rs_periods)
    output: list[dict[str, Any]] = []
    for index, bar in enumerate(bars):
        rs_values = {
            period: _relative_strength(
                dates[index], closes[index], dates, closes,
                bench_dates, bench_closes, bench_date_index, period,
            )
            for period in rs_periods
        }
        rs_composite = None
        if all(rs_values.get(period) is not None for period in rs_periods):
            weights = {63: 0.20, 126: 0.30, 252: 0.50}
            rs_composite = sum(rs_values[p] * weights[p] for p in rs_periods)

        volume_average = avg_volume20[index - 1] if index > 0 else None
        # Compare today's volume with the preceding 20 observations, excluding today.
        if index >= 20:
            volume_average = fmean(volumes[index - 20:index])
        else:
            volume_average = None
        atr_value = atr[index]
        high52 = rolling_high52[index]
        low52 = rolling_low52[index]
        output.append({
            "trade_date": dates[index],
            "symbol": str(bar["symbol"]).upper(),
            "series": str(bar["series"]).upper(),
            "price_basis": "RAW",
            "close": closes[index],
            "sma_20": sma_values[20][index],
            "sma_50": sma_values[50][index],
            "sma_100": sma_values[100][index],
            "sma_150": sma_values[150][index],
            "sma_200": sma_values[200][index],
            "weekly_sma_30": weekly_sma30[index],
            "weekly_sma_30_slope_4w_pct": weekly_slope4[index],
            "rsi_14": rsi[index],
            "macd_line": macd_line[index],
            "macd_signal": macd_signal[index],
            "macd_histogram": macd_hist[index],
            "atr_14": atr_value,
            "atr_14_pct": (atr_value / closes[index] * 100.0) if atr_value is not None and closes[index] else None,
            "high_52w": high52,
            "low_52w": low52,
            "pct_from_52w_high": ((closes[index] / high52) - 1.0) * 100.0 if high52 else None,
            "pct_above_52w_low": ((closes[index] / low52) - 1.0) * 100.0 if low52 else None,
            "avg_volume_20": volume_average,
            "volume_ratio_20": (volumes[index] / volume_average) if volume_average and volume_average > 0 else None,
            "relative_strength_63": rs_values.get(63),
            "relative_strength_126": rs_values.get(126),
            "relative_strength_252": rs_values.get(252),
            "relative_strength_composite": rs_composite,
            "rs_percentile": None,
            "history_bars": index + 1,
            "weekly_history_bars": weekly_counts[index],
            "benchmark_code": benchmark_code if bench_dates else None,
            "calculation_version": "1.0.0",
        })
    return output


def assign_rs_percentiles(rows: list[dict[str, Any]]) -> None:
    """Assign date-wise cross-sectional percentiles in-place, ties get average rank."""
    by_date: dict[date, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("relative_strength_composite") is not None:
            by_date.setdefault(row["trade_date"], []).append(row)
    for peers in by_date.values():
        if len(peers) < 2:
            continue
        ordered = sorted(peers, key=lambda item: item["relative_strength_composite"])
        start = 0
        while start < len(ordered):
            end = start + 1
            value = ordered[start]["relative_strength_composite"]
            while end < len(ordered) and ordered[end]["relative_strength_composite"] == value:
                end += 1
            average_rank = ((start + 1) + end) / 2.0
            percentile = ((average_rank - 1.0) / (len(ordered) - 1.0)) * 100.0
            for row in ordered[start:end]:
                row["rs_percentile"] = percentile
            start = end
