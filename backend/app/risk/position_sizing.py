from dataclasses import dataclass
from math import floor


@dataclass(frozen=True)
class PositionSize:
    quantity: int
    risk_budget_inr: float
    risk_per_share_inr: float
    planned_risk_inr: float
    capital_required_inr: float


def calculate_position_size(
    *, capital_inr: float, risk_pct: float, entry_price: float, stop_price: float
) -> PositionSize:
    """Calculate whole-share cash-equity quantity from a fixed risk budget.

    This is a planning estimate only. It excludes slippage, gaps, taxes, brokerage,
    liquidity constraints and circuit-limit execution risk.
    """
    if capital_inr <= 0:
        raise ValueError("capital_inr must be positive")
    if not 0 < risk_pct <= 2:
        raise ValueError("risk_pct must be greater than 0 and no more than 2")
    if entry_price <= 0 or stop_price <= 0:
        raise ValueError("prices must be positive")
    if stop_price >= entry_price:
        raise ValueError("stop_price must be below entry_price for a long trade")

    risk_budget = capital_inr * risk_pct / 100
    risk_per_share = entry_price - stop_price
    quantity = floor(risk_budget / risk_per_share)
    return PositionSize(
        quantity=quantity,
        risk_budget_inr=risk_budget,
        risk_per_share_inr=risk_per_share,
        planned_risk_inr=quantity * risk_per_share,
        capital_required_inr=quantity * entry_price,
    )
