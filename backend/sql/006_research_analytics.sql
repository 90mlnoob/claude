-- Additive research analytics: point-in-time fundamentals and saved backtest runs.
-- Apply after migrations 001-005. No existing market data is modified.
CREATE TABLE IF NOT EXISTS security_fundamentals_quarterly (
  symbol VARCHAR(32) NOT NULL,
  fiscal_period_end DATE NOT NULL,
  reported_date DATE NOT NULL,
  quarterly_eps DECIMAL(20,6),
  quarterly_eps_growth_yoy_pct DECIMAL(12,4),
  sales_growth_yoy_pct DECIMAL(12,4),
  annual_eps_growth_3y_pct DECIMAL(12,4),
  return_on_equity_pct DECIMAL(12,4),
  institutional_ownership_change_pct DECIMAL(12,4),
  shares_outstanding_change_pct DECIMAL(12,4),
  source_name VARCHAR(64) NOT NULL,
  source_reference VARCHAR(255),
  source_sha256 CHAR(64),
  recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY(symbol, fiscal_period_end, reported_date),
  KEY ix_fundamentals_reported_symbol(reported_date, symbol),
  KEY ix_fundamentals_period(symbol, fiscal_period_end)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS research_backtest_runs (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  strategy_code VARCHAR(48) NOT NULL,
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  series VARCHAR(8) NOT NULL,
  initial_capital_inr DECIMAL(20,2) NOT NULL,
  parameters_json JSON NOT NULL,
  metrics_json JSON NOT NULL,
  status VARCHAR(24) NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  KEY ix_backtest_strategy_date(strategy_code, end_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
