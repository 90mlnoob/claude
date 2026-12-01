-- Additive migration for independent, explainable Minervini and Weinstein outputs.
-- Does not modify daily_ohlcv, security master or technical indicator snapshots.
-- Apply once after migration 004.

CREATE TABLE IF NOT EXISTS strategy_runs (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    strategy_code VARCHAR(48) NOT NULL,
    start_date DATE NULL,
    end_date DATE NOT NULL,
    series VARCHAR(8) NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6) NULL,
    status VARCHAR(32) NOT NULL,
    rows_evaluated BIGINT NOT NULL DEFAULT 0,
    pass_count BIGINT NOT NULL DEFAULT 0,
    fail_count BIGINT NOT NULL DEFAULT 0,
    not_evaluable_count BIGINT NOT NULL DEFAULT 0,
    status_counts JSON NULL,
    calculation_version VARCHAR(32) NOT NULL,
    error_summary LONGTEXT NULL,
    KEY ix_strategy_runs_code_date (strategy_code, end_date),
    KEY ix_strategy_runs_status (status, started_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS strategy_signals (
    signal_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    series VARCHAR(8) NOT NULL,
    strategy_code VARCHAR(48) NOT NULL,
    run_id BIGINT NOT NULL,
    status VARCHAR(32) NOT NULL,
    stage VARCHAR(24) NULL,
    score DECIMAL(8,3) NULL,
    conditions_json JSON NOT NULL,
    explanation TEXT NOT NULL,
    calculation_version VARCHAR(32) NOT NULL,
    calculated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (signal_date, symbol, series, strategy_code),
    KEY ix_strategy_signals_lookup (strategy_code, signal_date, series, status),
    KEY ix_strategy_signals_score (strategy_code, signal_date, score),
    CONSTRAINT fk_strategy_signals_run FOREIGN KEY (run_id)
        REFERENCES strategy_runs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
