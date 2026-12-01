from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Indian Market Intelligence"
    environment: str = "local"
    market_universe: str = "NSE"
    base_capital_inr: float = 1_000_000.0
    risk_per_trade_pct: float = 1.0
    trading_enabled: bool = False
    benchmark_index_code: str = "NIFTY_50"

    model_config = SettingsConfigDict(env_prefix="IMI_", env_file=".env", extra="ignore")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
