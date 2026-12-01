"""Portfolio guardrails and position planning. Planning only; never routes orders."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from math import floor
from typing import Iterable, Mapping, Any
from app.risk.position_sizing import calculate_position_size

@dataclass(frozen=True)
class TradePlan:
    symbol: str
    entry_price: float
    stop_price: float
    target_price: float
    quantity: int
    capital_required_inr: float
    planned_risk_inr: float
    reward_risk: float
    status: str
    warnings: tuple[str, ...]


def build_trade_plan(*, symbol: str, capital_inr: float, risk_pct: float,
                     entry_price: float, stop_price: float, target_price: float,
                     open_positions: Iterable[Mapping[str, Any]] = (),
                     sector: str | None = None, max_positions: int = 8,
                     max_heat_pct: float = 6.0, max_sector_exposure_pct: float = 30.0,
                     liquidity_avg_turnover_inr: float | None = None,
                     max_participation_pct: float = 5.0) -> dict[str, Any]:
    sizing = calculate_position_size(capital_inr=capital_inr, risk_pct=risk_pct,
                                     entry_price=entry_price, stop_price=stop_price)
    if target_price <= entry_price:
        raise ValueError("target_price must be above entry_price for a long plan")
    rr = (target_price-entry_price)/(entry_price-stop_price)
    # Cash-equity plans cannot use leverage: cap risk-sized quantity by available capital.
    cash_quantity = floor(capital_inr / entry_price)
    quantity = min(sizing.quantity, cash_quantity)
    planned_risk = quantity * sizing.risk_per_share_inr
    capital_required = quantity * entry_price
    positions = list(open_positions)
    current_heat = sum(float(p.get("risk_inr", 0)) for p in positions)
    sector_exposure = sum(float(p.get("market_value_inr", 0)) for p in positions if sector and p.get("sector")==sector)
    proposed_exposure = capital_required
    warnings = []
    if len(positions) >= max_positions: warnings.append("MAX_OPEN_POSITIONS_REACHED")
    if current_heat+planned_risk > capital_inr*max_heat_pct/100: warnings.append("PORTFOLIO_HEAT_LIMIT_EXCEEDED")
    if sector_exposure+proposed_exposure > capital_inr*max_sector_exposure_pct/100: warnings.append("SECTOR_EXPOSURE_LIMIT_EXCEEDED")
    if rr < 2: warnings.append("REWARD_RISK_BELOW_2R")
    if liquidity_avg_turnover_inr is not None and proposed_exposure > liquidity_avg_turnover_inr*max_participation_pct/100:
        warnings.append("ORDER_EXCEEDS_LIQUIDITY_PARTICIPATION_LIMIT")
    if quantity <= 0: warnings.append("POSITION_SIZE_ZERO")
    if cash_quantity < sizing.quantity: warnings.append("POSITION_CAPPED_BY_AVAILABLE_CAPITAL")
    return asdict(TradePlan(symbol=symbol.upper(), entry_price=entry_price, stop_price=stop_price,
        target_price=target_price, quantity=quantity, capital_required_inr=round(capital_required,2),
        planned_risk_inr=round(planned_risk,2), reward_risk=round(rr,2),
        status="REVIEW_REQUIRED" if warnings else "PLAN_WITHIN_GUARDRAILS", warnings=tuple(warnings)))
