from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    app_name: str
    environment: str
    market_universe: str
    trading_enabled: bool = False


class RiskProfileResponse(BaseModel):
    base_capital_inr: float = Field(gt=0)
    risk_per_trade_pct: float = Field(gt=0, le=2)
    planned_risk_amount_inr: float = Field(gt=0)
    execution_mode: str = "manual_only"
