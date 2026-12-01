"""Transparent estimates of NSE cash-equity charges; not a contract-note replacement.

Rates are configuration data and should be rechecked against the broker/exchange tariff
before relying on them. DP charges are supplied by the caller because they can vary by
account and are charged per delivery sell debit, not as a turnover percentage.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict

@dataclass(frozen=True)
class BrokerProfile:
    code: str
    delivery_brokerage_pct: float
    delivery_brokerage_cap: float
    delivery_brokerage_min: float
    intraday_brokerage_pct: float
    intraday_brokerage_cap: float
    intraday_brokerage_min: float

PROFILES = {
    "ZERODHA": BrokerProfile("ZERODHA", 0.0, 0.0, 0.0, 0.03, 20.0, 0.0),
    "GROWW": BrokerProfile("GROWW", 0.1, 20.0, 5.0, 0.1, 20.0, 5.0),
}

def _brokerage(turnover: float, pct: float, cap: float, minimum: float) -> float:
    if turnover <= 0:
        return 0.0
    raw = turnover * pct / 100.0
    if cap:
        raw = min(raw, cap)
    if minimum:
        raw = max(raw, min(minimum, turnover * 0.025))
    return round(raw, 2)

def estimate_nse_equity_charges(*, broker: str, buy_value: float, sell_value: float,
                                 product: str = "DELIVERY", dp_charge: float = 0.0,
                                 exchange_rate_pct: float = 0.00307,
                                 include_ipft: bool = True) -> dict:
    """Estimate total charges for a completed buy+sell round trip.

    Values in INR. Delivery STT is 0.1% on both sides; intraday STT is 0.025%
    on sell only. Stamp duty is buy-side only. GST applies to brokerage, exchange,
    SEBI, IPFT and DP charges, not STT or stamp duty.
    """
    code = broker.upper().strip()
    if code not in PROFILES:
        raise ValueError("broker must be ZERODHA or GROWW")
    mode = product.upper().strip()
    if mode not in {"DELIVERY", "INTRADAY"}:
        raise ValueError("product must be DELIVERY or INTRADAY")
    buy, sell, dp = float(buy_value), float(sell_value), float(dp_charge)
    if min(buy, sell, dp) < 0 or buy == 0 or sell == 0:
        raise ValueError("buy_value and sell_value must be positive; dp_charge cannot be negative")
    p = PROFILES[code]
    if mode == "DELIVERY":
        buy_broker = _brokerage(buy, p.delivery_brokerage_pct, p.delivery_brokerage_cap, p.delivery_brokerage_min)
        sell_broker = _brokerage(sell, p.delivery_brokerage_pct, p.delivery_brokerage_cap, p.delivery_brokerage_min)
        stt = (buy + sell) * 0.001
        stamp = buy * 0.00015
        dp_fee = dp
    else:
        buy_broker = _brokerage(buy, p.intraday_brokerage_pct, p.intraday_brokerage_cap, p.intraday_brokerage_min)
        sell_broker = _brokerage(sell, p.intraday_brokerage_pct, p.intraday_brokerage_cap, p.intraday_brokerage_min)
        stt = sell * 0.00025
        stamp = buy * 0.00003
        dp_fee = 0.0
    brokerage = buy_broker + sell_broker
    exchange = (buy + sell) * exchange_rate_pct / 100.0
    sebi = (buy + sell) * 10.0 / 10_000_000.0
    ipft = (buy + sell) * 0.000001 if include_ipft else 0.0
    gst_base = brokerage + exchange + sebi + ipft + dp_fee
    gst = gst_base * 0.18
    parts = {"brokerage": brokerage, "stt": stt, "exchange_transaction": exchange,
             "sebi_turnover": sebi, "ipft": ipft, "stamp_duty": stamp,
             "dp_charge": dp_fee, "gst": gst}
    total = sum(parts.values())
    return {"broker": code, "product": mode, "buy_value_inr": round(buy, 2),
            "sell_value_inr": round(sell, 2), "charges_inr": {k: round(v, 2) for k,v in parts.items()},
            "estimated_total_charges_inr": round(total, 2),
            "effective_cost_pct_of_round_trip_turnover": round(total/(buy+sell)*100, 4),
            "assumptions": ["NSE equity tariff rates; verify current tariff before trading.",
                "DP charge is account-specific and was supplied as an input.",
                "Slippage, market impact, auction penalties and demat AMC are excluded.",
                "This estimate is not a contract note or tax advice."]}

def broker_profiles() -> list[dict]:
    return [asdict(PROFILES[k]) for k in sorted(PROFILES)]
