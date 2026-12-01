"""Sector rotation from configured NSE sector-index OHLCV history."""
from __future__ import annotations
from collections import defaultdict
from typing import Mapping, Any, Iterable


def rank_sector_indices(rows: Iterable[Mapping[str, Any]], *, as_of=None,
                        benchmark_returns: Mapping[int, float] | None = None) -> list[dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        if as_of is None or row["trade_date"] <= as_of:
            grouped[row["index_code"]].append(row)
    benchmark_returns = benchmark_returns or {}
    ranked = []
    broad_market_codes = {"NIFTY_50", "NIFTY_100", "NIFTY_200", "NIFTY_500", "NIFTY_NEXT_50", "NIFTY_MIDCAP_150", "NIFTY_SMALLCAP_250"}
    for code, bars in grouped.items():
        if code.upper() in broad_market_codes:
            continue
        bars.sort(key=lambda x: x["trade_date"])
        closes = [float(x["close"]) for x in bars]
        if len(closes) < 64 or closes[-1] <= 0:
            continue
        returns = {}
        for period in (63, 126, 252):
            returns[period] = (closes[-1] / closes[-1-period] - 1) * 100 if len(closes) > period else None
        valid = [returns[p] for p in (63,126,252) if returns[p] is not None]
        composite = sum(returns[p] * w for p,w in ((63,.2),(126,.3),(252,.5)) if returns[p] is not None) / sum(w for p,w in ((63,.2),(126,.3),(252,.5)) if returns[p] is not None)
        relative = {p: (returns[p]-benchmark_returns[p]) if returns[p] is not None and p in benchmark_returns else None for p in (63,126,252)}
        rel_values=[(relative[p],w) for p,w in ((63,.2),(126,.3),(252,.5)) if relative[p] is not None]
        rel_composite=(sum(v*w for v,w in rel_values)/sum(w for _,w in rel_values)) if rel_values else None
        ranked.append({"index_code": code, "as_of": bars[-1]["trade_date"], "observations": len(bars),
                       "return_63_pct": returns[63], "return_126_pct": returns[126],
                       "return_252_pct": returns[252], "composite_return_pct": round(composite,2),
                       "relative_63_pct": relative[63], "relative_126_pct": relative[126],
                       "relative_252_pct": relative[252],
                       "relative_composite_pct": round(rel_composite,2) if rel_composite is not None else None})
    has_relative=any(x["relative_composite_pct"] is not None for x in ranked)
    ranked.sort(key=lambda x: (x["relative_composite_pct"] if has_relative and x["relative_composite_pct"] is not None else x["composite_return_pct"]), reverse=True)
    for i, row in enumerate(ranked, 1):
        row["rank"] = i
        row["ranking_basis"] = "RELATIVE_TO_BENCHMARK" if has_relative else "ABSOLUTE_RETURN_BENCHMARK_MISSING"
        row["rotation_bucket"] = "LEADING" if i <= max(1, len(ranked)//3) else ("LAGGING" if i > (2*len(ranked))//3 else "IMPROVING_OR_NEUTRAL")
    return ranked


def _quarterly_returns(closes: list[float]) -> dict[int, float | None]:
    """Non-overlapping 63-session returns for the latest four quarters."""
    result: dict[int, float | None] = {}
    for quarter in range(1, 5):
        end_idx = len(closes) - 1 - (quarter - 1) * 63
        start_idx = end_idx - 63
        if start_idx >= 0 and closes[start_idx] > 0:
            result[quarter] = (closes[end_idx] / closes[start_idx] - 1.0) * 100.0
        else:
            result[quarter] = None
    return result


def _weighted_available(values: Mapping[int, float | None], weights: Mapping[int, float]) -> float | None:
    pairs = [(values.get(k), w) for k, w in weights.items() if values.get(k) is not None]
    if not pairs:
        return None
    return sum(float(v) * w for v, w in pairs) / sum(w for _, w in pairs)


def _weekly_last_closes(bars: list[Mapping[str, Any]]) -> list[float]:
    """Last available close per ISO week, with bars already sorted by date."""
    weekly: dict[tuple[int, int], float] = {}
    for bar in bars:
        d = bar["trade_date"]
        iso = d.isocalendar()
        weekly[(iso.year, iso.week)] = float(bar["close"])
    return list(weekly.values())


def _rrg_quadrant(sector_bars: list[Mapping[str, Any]], benchmark_bars: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Transparent RRG-style approximation; not proprietary JdK coefficients."""
    sector = _weekly_last_closes(sorted(sector_bars, key=lambda x: x["trade_date"]))
    bench = _weekly_last_closes(sorted(benchmark_bars, key=lambda x: x["trade_date"]))
    # Align the most recent weekly observations; official index series generally share the same calendar.
    n = min(len(sector), len(bench))
    if n < 30:
        return {"rs_ratio": None, "rs_momentum": None, "rrg_quadrant": "NOT_EVALUABLE"}
    relative = [100.0 * sector[-n+i] / bench[-n+i] for i in range(n) if bench[-n+i] > 0]
    if len(relative) < 30:
        return {"rs_ratio": None, "rs_momentum": None, "rrg_quadrant": "NOT_EVALUABLE"}
    # Ratio of 13-week and 26-week simple means; 4-week rate of change is momentum.
    fast = sum(relative[-13:]) / 13
    slow = sum(relative[-26:]) / 26
    ratio = 100.0 * fast / slow if slow else None
    old_fast = sum(relative[-17:-4]) / 13
    old_slow = sum(relative[-30:-4]) / 26
    old_ratio = 100.0 * old_fast / old_slow if old_slow else None
    momentum = 100.0 * ratio / old_ratio if ratio is not None and old_ratio else None
    if ratio is None or momentum is None:
        quadrant = "NOT_EVALUABLE"
    elif ratio >= 100 and momentum >= 100:
        quadrant = "LEADING"
    elif ratio >= 100 and momentum < 100:
        quadrant = "WEAKENING"
    elif ratio < 100 and momentum < 100:
        quadrant = "LAGGING"
    else:
        quadrant = "IMPROVING"
    return {"rs_ratio": round(ratio, 2) if ratio is not None else None,
            "rs_momentum": round(momentum, 2) if momentum is not None else None,
            "rrg_quadrant": quadrant}


def rank_sector_constituents(memberships, histories, *, as_of=None, benchmark_returns=None,
                             sector_index_histories=None, benchmark_history=None):
    """Rank sectors using official sector-index RS when available and constituent breadth.

    Official NSE sector-index returns are the primary price-leadership signal (their index
    methodology supplies the index weighting). Constituent returns provide an equal-weighted
    cross-sectional fallback and breadth confirmation, not a claim about index weighting.
    RS score uses O'Neil-inspired quarterly weighting: latest quarter 40%, prior quarters
    20% each. This is an original transparent approximation, not MarketSmith's proprietary rank.
    """
    benchmark_returns = benchmark_returns or {}
    sector_index_histories = sector_index_histories or {}
    grouped = defaultdict(list)
    for member in memberships:
        grouped[member["index_code"]].append(member)

    benchmark_quarters = None
    if benchmark_history:
        bench_bars = sorted([b for b in benchmark_history if as_of is None or b["trade_date"] <= as_of],
                            key=lambda x: x["trade_date"])
        benchmark_quarters = _quarterly_returns([float(b["close"]) for b in bench_bars])

    output = []
    weights = {1: .40, 2: .20, 3: .20, 4: .20}
    for code, members in grouped.items():
        per_period = {63: [], 126: [], 252: []}
        quarterly_cross_section = {1: [], 2: [], 3: [], 4: []}
        above50 = above200 = eligible50 = eligible200 = 0
        contributing_symbols = set()
        for member in members:
            bars = sorted([b for b in histories.get(member["symbol"], [])
                           if as_of is None or b["trade_date"] <= as_of], key=lambda x: x["trade_date"])
            if not bars:
                continue
            latest = bars[-1]
            close = float(latest["close"])
            if latest.get("sma_50") is not None:
                eligible50 += 1
                above50 += int(close > float(latest["sma_50"]))
            if latest.get("sma_200") is not None:
                eligible200 += 1
                above200 += int(close > float(latest["sma_200"]))
            q_returns = _quarterly_returns([float(b["close"]) for b in bars])
            for q, value in q_returns.items():
                if value is not None:
                    quarterly_cross_section[q].append(value)
            for period in (63, 126, 252):
                if len(bars) > period and float(bars[-period-1]["close"]) > 0:
                    per_period[period].append((close / float(bars[-period-1]["close"]) - 1) * 100)
                    contributing_symbols.add(member["symbol"])

        constituent_returns = {p: (sum(vals) / len(vals) if vals else None)
                                for p, vals in per_period.items()}
        constituent_quarters = {q: (sum(vals) / len(vals) if vals else None)
                                for q, vals in quarterly_cross_section.items()}

        official_bars = sorted([b for b in sector_index_histories.get(code, [])
                                if as_of is None or b["trade_date"] <= as_of],
                               key=lambda x: x["trade_date"])
        official_quarters = (_quarterly_returns([float(b["close"]) for b in official_bars])
                             if official_bars else None)
        # Use official sector-index series where available; otherwise use equal-weighted constituent proxy.
        primary_quarters = official_quarters if official_quarters and any(v is not None for v in official_quarters.values()) else constituent_quarters
        primary_source = "OFFICIAL_SECTOR_INDEX" if primary_quarters is official_quarters else "EQUAL_WEIGHTED_CONSTITUENT_PROXY"
        if benchmark_quarters:
            relative_quarters = {q: (primary_quarters.get(q) - benchmark_quarters.get(q)
                                     if primary_quarters.get(q) is not None and benchmark_quarters.get(q) is not None
                                     else None) for q in range(1, 5)}
        else:
            # Do not label absolute sector returns as relative strength when benchmark history is absent.
            relative_quarters = {q: None for q in range(1, 5)}

        rs_score = _weighted_available(relative_quarters, weights)
        weighted_returns = [(constituent_returns[p], w) for p, w in ((63, .2), (126, .3), (252, .5))
                            if constituent_returns[p] is not None]
        constituent_composite = (sum(v*w for v, w in weighted_returns) / sum(w for _, w in weighted_returns)
                                 if weighted_returns else None)
        relative = {p: (constituent_returns[p] - benchmark_returns[p]
                        if constituent_returns[p] is not None and p in benchmark_returns else None)
                    for p in (63, 126, 252)}
        breadth50 = 100 * above50 / eligible50 if eligible50 else None
        breadth200 = 100 * above200 / eligible200 if eligible200 else None
        breadth_values = [v for v in (breadth50, breadth200) if v is not None]
        breadth_score = sum(breadth_values) / len(breadth_values) if breadth_values else None
        rrg = _rrg_quadrant(official_bars, benchmark_history or []) if official_bars and benchmark_history else {
            "rs_ratio": None, "rs_momentum": None, "rrg_quadrant": "NOT_EVALUABLE"}
        output.append({
            "index_code": code,
            "sector_name": members[0].get("sector_name") or members[0].get("index_name") or code,
            "as_of": max((b["trade_date"] for b in official_bars), default=max(
                (b["trade_date"] for m in members for b in histories.get(m["symbol"], [])
                 if as_of is None or b["trade_date"] <= as_of), default=as_of)),
            "constituents_in_snapshot": len({m["symbol"] for m in members}),
            "constituents_with_price_history": len(contributing_symbols),
            "return_63_pct": round(constituent_returns[63], 2) if constituent_returns[63] is not None else None,
            "return_126_pct": round(constituent_returns[126], 2) if constituent_returns[126] is not None else None,
            "return_252_pct": round(constituent_returns[252], 2) if constituent_returns[252] is not None else None,
            "relative_63_pct": round(relative[63], 2) if relative[63] is not None else None,
            "relative_126_pct": round(relative[126], 2) if relative[126] is not None else None,
            "relative_252_pct": round(relative[252], 2) if relative[252] is not None else None,
            "composite_return_pct": round(constituent_composite, 2) if constituent_composite is not None else None,
            "relative_composite_pct": round(rs_score, 2) if rs_score is not None else None,
            "relative_quarter_1_pct": round(relative_quarters[1], 2) if relative_quarters[1] is not None else None,
            "relative_quarter_2_pct": round(relative_quarters[2], 2) if relative_quarters[2] is not None else None,
            "relative_quarter_3_pct": round(relative_quarters[3], 2) if relative_quarters[3] is not None else None,
            "relative_quarter_4_pct": round(relative_quarters[4], 2) if relative_quarters[4] is not None else None,
            "ranking_source": primary_source,
            "pct_above_50dma": round(breadth50, 2) if breadth50 is not None else None,
            "pct_above_200dma": round(breadth200, 2) if breadth200 is not None else None,
            "breadth_score": round(breadth_score, 2) if breadth_score is not None else None,
            "breadth_50dma_coverage": eligible50,
            "breadth_200dma_coverage": eligible200,
            **rrg,
        })

    # Rank sectors on price leadership, then blend in breadth as a confirmation factor.
    scored = [x for x in output if x["relative_composite_pct"] is not None]
    if scored:
        sorted_rs = sorted(scored, key=lambda x: x["relative_composite_pct"], reverse=True)
        n = len(sorted_rs)
        for i, row in enumerate(sorted_rs, 1):
            row["rs_rank"] = i
            row["rs_percentile"] = round(100 * (n - i + 1) / n, 1)
        for row in output:
            if row not in scored:
                row["rs_rank"] = None
                row["rs_percentile"] = None
        ranked_for_score = sorted(output, key=lambda x: (
            x["relative_composite_pct"] is None,
            -(x["relative_composite_pct"] if x["relative_composite_pct"] is not None else -1e9)))
        for i, row in enumerate(ranked_for_score, 1):
            breadth_component = row["breadth_score"] if row["breadth_score"] is not None else 50.0
            row["sector_score"] = round((row["rs_percentile"] or 0) * .80 + breadth_component * .20, 1)
        output.sort(key=lambda x: x["sector_score"], reverse=True)
        for rank, row in enumerate(output, 1):
            row["rank"] = rank
            row["ranking_basis"] = "RELATIVE_STRENGTH_80_BREADTH_20"
    else:
        output.sort(key=lambda x: x["composite_return_pct"] if x["composite_return_pct"] is not None else -1e9,
                    reverse=True)
        for rank, row in enumerate(output, 1):
            row["rank"] = rank
            row["sector_score"] = None
            row["rs_rank"] = None
            row["rs_percentile"] = None
            row["ranking_basis"] = "ABSOLUTE_RETURN_BENCHMARK_MISSING"

    for row in output:
        q = row.get("rrg_quadrant")
        if q in {"LEADING", "IMPROVING"}:
            row["rotation_bucket"] = q
        elif q in {"WEAKENING", "LAGGING"}:
            row["rotation_bucket"] = q
        else:
            row["rotation_bucket"] = "NOT_EVALUABLE"
    return output
