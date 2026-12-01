"""Conservative long-only daily-bar backtester with next-open fills and explicit costs."""
from __future__ import annotations
from collections import defaultdict
from datetime import date
from math import sqrt
from typing import Iterable, Mapping, Any


def run_backtest(bars: Iterable[Mapping[str, Any]], signals: Iterable[Mapping[str, Any]], *,
                 initial_capital: float=1_000_000, risk_pct: float=1.0,
                 stop_atr_multiple: float=2.0, reward_risk: float=2.0,
                 max_holding_sessions: int=40, round_trip_cost_pct: float=0.5,
                 sell_tax_bps: float=0.0, max_positions: int=8,
                 max_portfolio_heat_pct: float=6.0) -> dict[str, Any]:
    """Signals at close t enter at open t+1; stop/target evaluated on subsequent OHLC bars.

    If stop and target both touch in one bar, stop is assumed first (conservative).
    Open gaps through stops are filled at open less slippage. Capital is cash-only.
    """
    by_symbol: dict[str,list[Mapping[str,Any]]] = defaultdict(list)
    for b in bars: by_symbol[b["symbol"]].append(b)
    for values in by_symbol.values(): values.sort(key=lambda x:x["trade_date"])
    signal_dates = {(s["symbol"],s["signal_date"]) for s in signals if s.get("status") in {"BREAKOUT","PASS","STAGE_2"}}
    calendar = sorted({b["trade_date"] for values in by_symbol.values() for b in values})
    by_date_symbol = {(b["trade_date"],b["symbol"]):b for values in by_symbol.values() for b in values}
    cash=float(initial_capital); positions={}; trades=[]; equity_curve=[]
    if round_trip_cost_pct < 0 or round_trip_cost_pct >= 100:
        raise ValueError("round_trip_cost_pct must be between 0 and 100")
    # The configured 0.5% is the total estimated friction for a completed buy+sell.
    # Split it evenly across entry and exit so it is not charged twice as 0.5% per leg.
    cost_rate = float(round_trip_cost_pct) / 200
    cost_model = "ALL_IN_ROUND_TRIP_PERCENT"
    effective_round_trip_pct = float(round_trip_cost_pct)
    for i, day in enumerate(calendar):
        # Exits first; intraday stop/target resolution is pessimistic.
        for symbol, pos in list(positions.items()):
            bar=by_date_symbol.get((day,symbol))
            if bar is None or day <= pos["entry_date"]: continue
            op,lo,hi,cl=map(float,(bar["open"],bar["low"],bar["high"],bar["close"]))
            exit_price=None; reason=None
            if op <= pos["stop"]: exit_price=op; reason="GAP_STOP"
            elif lo <= pos["stop"]: exit_price=pos["stop"]; reason="STOP"
            elif hi >= pos["target"]: exit_price=pos["target"]; reason="TARGET"
            elif pos["age"]+1 >= max_holding_sessions: exit_price=cl; reason="TIME_EXIT"
            if exit_price is not None:
                fill=exit_price*(1-cost_rate-sell_tax_bps/10000)
                proceeds=fill*pos["qty"]; cash+=proceeds
                pnl=proceeds-pos["cost_basis"]
                trades.append({"symbol":symbol,"entry_date":pos["entry_date"],"exit_date":day,
                    "entry_price":pos["entry"],"exit_price":round(fill,4),"quantity":pos["qty"],
                    "pnl_inr":round(pnl,2),"return_pct":round(pnl/pos["cost_basis"]*100,2),"exit_reason":reason})
                del positions[symbol]
            else: pos["age"]+=1
        # Entries on next session open, based on prior close signal.
        if i>0:
            prior=calendar[i-1]
            todays=[sym for sym,d in signal_dates if d==prior and sym not in positions]
            for symbol in sorted(todays):
                if len(positions)>=max_positions: break
                bar=by_date_symbol.get((day,symbol))
                prev=by_date_symbol.get((prior,symbol))
                if not bar or not prev: continue
                entry=float(bar["open"])*(1+cost_rate)
                atr=prev.get("atr_14")
                if atr is None or float(atr)<=0: continue
                stop=entry-stop_atr_multiple*float(atr)
                if stop<=0 or stop>=entry: continue
                risk_budget=initial_capital*risk_pct/100
                open_heat=sum(p["qty"]*(p["entry"]-p["stop"]) for p in positions.values())
                remaining_heat=max(0.0,initial_capital*max_portfolio_heat_pct/100-open_heat)
                qty=int(min(risk_budget,remaining_heat)/(entry-stop))
                qty=min(qty,int(cash/(entry*(1+cost_rate))))
                if qty<=0: continue
                cost=qty*entry
                cash-=cost
                positions[symbol]={"entry_date":day,"entry":entry,"stop":stop,
                    "target":entry+reward_risk*(entry-stop),"qty":qty,"cost_basis":cost,"age":0}
        market_value=sum(pos["qty"]*float(by_date_symbol.get((day,sym),{"close":pos["entry"]})["close"]) for sym,pos in positions.items())
        equity_curve.append({"date":day,"equity":round(cash+market_value,2),"cash":round(cash,2),"open_positions":len(positions)})
    # Force-close remaining holdings at final close to avoid unreported open risk.
    if calendar:
        day=calendar[-1]
        for symbol,pos in list(positions.items()):
            bar=by_date_symbol.get((day,symbol)); px=float(bar["close"]) if bar else pos["entry"]
            fill=px*(1-cost_rate-sell_tax_bps/10000); proceeds=fill*pos["qty"]; cash+=proceeds
            pnl=proceeds-pos["cost_basis"]
            trades.append({"symbol":symbol,"entry_date":pos["entry_date"],"exit_date":day,"entry_price":pos["entry"],
                "exit_price":round(fill,4),"quantity":pos["qty"],"pnl_inr":round(pnl,2),
                "return_pct":round(pnl/pos["cost_basis"]*100,2),"exit_reason":"END_OF_TEST"})
        if equity_curve: equity_curve[-1].update(equity=round(cash,2),cash=round(cash,2),open_positions=0)
    pnls=[t["pnl_inr"] for t in trades]; wins=[p for p in pnls if p>0]
    gross_profit=sum(wins); gross_loss=abs(sum(p for p in pnls if p<0))
    peak=initial_capital; max_dd=0.0
    for point in equity_curve:
        peak=max(peak,point["equity"]); max_dd=min(max_dd,(point["equity"]/peak-1)*100)
    total_return=(cash/initial_capital-1)*100 if initial_capital else 0
    daily_returns=[]
    for a,b in zip(equity_curve,equity_curve[1:]):
        if a["equity"]: daily_returns.append(b["equity"]/a["equity"]-1)
    avg=sum(daily_returns)/len(daily_returns) if daily_returns else 0
    vol=(sum((x-avg)**2 for x in daily_returns)/max(1,len(daily_returns)-1))**.5 if daily_returns else 0
    sharpe=(avg/vol*sqrt(252)) if vol else None
    return {"initial_capital_inr":initial_capital,"final_equity_inr":round(cash,2),"total_return_pct":round(total_return,2),
        "trade_count":len(trades),"win_rate_pct":round(len(wins)/len(trades)*100,2) if trades else None,
        "profit_factor":round(gross_profit/gross_loss,3) if gross_loss else (None if not gross_profit else "INF"),
        "max_drawdown_pct":round(max_dd,2),"sharpe_daily_annualized":round(sharpe,3) if sharpe is not None else None,
        "cost_assumptions":{"model":cost_model,"round_trip_cost_pct":effective_round_trip_pct,
            "estimated_cost_per_side_pct":round(cost_rate*100,4),"additional_sell_tax_bps":sell_tax_bps,
            "max_portfolio_heat_pct":max_portfolio_heat_pct},
        "limitations":["Research backtest, not a live-performance claim","Current database universe may contain survivorship bias",
        "Raw-price corporate-action adjustments are not validated","No circuit-limit or partial-fill simulation","Signals enter next session open; same-bar stop is pessimistically resolved"],
        "trades":trades,"equity_curve":equity_curve}
