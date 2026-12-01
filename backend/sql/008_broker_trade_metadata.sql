-- Record which broker was used for manually executed journal trades.
-- Apply after 007. Does not connect to brokers or route orders.
ALTER TABLE paper_trades
  ADD COLUMN broker_code VARCHAR(16) NULL AFTER sector,
  ADD COLUMN fees_inr DECIMAL(18,2) NOT NULL DEFAULT 0 AFTER broker_code;
