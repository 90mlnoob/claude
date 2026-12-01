-- Manual paper-trade journal. This schema cannot submit or route broker orders.
-- Apply after 006. Existing market data and strategy signals are untouched.
CREATE TABLE IF NOT EXISTS paper_trades (
  id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  symbol VARCHAR(32) NOT NULL,
  side VARCHAR(8) NOT NULL DEFAULT 'LONG',
  entry_date DATE NOT NULL,
  entry_price DECIMAL(18,4) NOT NULL,
  quantity INT NOT NULL,
  initial_stop DECIMAL(18,4) NOT NULL,
  target_price DECIMAL(18,4),
  sector VARCHAR(64),
  status VARCHAR(12) NOT NULL DEFAULT 'OPEN',
  exit_date DATE,
  exit_price DECIMAL(18,4),
  notes TEXT,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  KEY ix_paper_trades_status_symbol(status, symbol),
  KEY ix_paper_trades_entry_date(entry_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
