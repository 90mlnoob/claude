-- Additive MySQL 8.0 migration for benchmark prices and technical indicators.
-- Does not alter or rewrite daily_ohlcv, securities, listings or corporate actions.
-- Apply once in MySQL Workbench after migrations 001-003.

CREATE TABLE IF NOT EXISTS market_indices (
    index_code VARCHAR(32) NOT NULL PRIMARY KEY,
    index_name VARCHAR(128) NOT NULL,
    exchange_code VARCHAR(16) NOT NULL DEFAULT 'NSE',
    is_benchmark CHAR(1) NOT NULL DEFAULT 'N',
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    KEY ix_market_indices_benchmark (is_benchmark, exchange_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS index_ohlcv (
    trade_date DATE NOT NULL,
    index_code VARCHAR(32) NOT NULL,
    open DECIMAL(18,4) NOT NULL,
    high DECIMAL(18,4) NOT NULL,
    low DECIMAL(18,4) NOT NULL,
    close DECIMAL(18,4) NOT NULL,
    volume BIGINT,
    turnover_inr DECIMAL(22,4),
    source_name VARCHAR(100),
    source_sha256 CHAR(64),
    recorded_at DATETIME(6) NOT NULL,
    PRIMARY KEY (trade_date, index_code),
    KEY ix_index_ohlcv_code_date (index_code, trade_date),
    CONSTRAINT fk_index_ohlcv_index FOREIGN KEY (index_code)
        REFERENCES market_indices (index_code),
    CONSTRAINT chk_index_ohlcv_prices CHECK (
        low > 0 AND low <= open AND low <= close
        AND high >= open AND high >= close AND low <= high
    ),
    CONSTRAINT chk_index_ohlcv_volume CHECK (volume IS NULL OR volume >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS benchmark_data_import_runs (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    index_code VARCHAR(32) NOT NULL,
    source_file VARCHAR(255) NOT NULL,
    source_sha256 CHAR(64) NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6),
    status VARCHAR(24) NOT NULL,
    rows_read BIGINT NOT NULL DEFAULT 0,
    rows_loaded BIGINT NOT NULL DEFAULT 0,
    error_summary LONGTEXT,
    KEY ix_benchmark_import_code_date (index_code, started_at),
    CONSTRAINT fk_benchmark_run_index FOREIGN KEY (index_code)
        REFERENCES market_indices (index_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS benchmark_data_source_records (
    import_run_id BIGINT NOT NULL,
    source_row_number INT NOT NULL,
    raw_record JSON NOT NULL,
    PRIMARY KEY (import_run_id, source_row_number),
    CONSTRAINT fk_benchmark_source_run FOREIGN KEY (import_run_id)
        REFERENCES benchmark_data_import_runs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS technical_indicator_runs (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6),
    start_date DATE,
    end_date DATE NOT NULL,
    series VARCHAR(8) NOT NULL,
    price_basis VARCHAR(24) NOT NULL,
    benchmark_code VARCHAR(32),
    status VARCHAR(32) NOT NULL,
    symbols_processed INT NOT NULL DEFAULT 0,
    rows_read BIGINT NOT NULL DEFAULT 0,
    rows_written BIGINT NOT NULL DEFAULT 0,
    benchmark_rows INT NOT NULL DEFAULT 0,
    warning_summary LONGTEXT,
    error_summary LONGTEXT,
    KEY ix_indicator_runs_date_status (end_date, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS technical_indicator_snapshots (
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    series VARCHAR(8) NOT NULL,
    price_basis VARCHAR(24) NOT NULL,
    close DECIMAL(18,4) NOT NULL,
    sma_20 DECIMAL(20,8),
    sma_50 DECIMAL(20,8),
    sma_100 DECIMAL(20,8),
    sma_150 DECIMAL(20,8),
    sma_200 DECIMAL(20,8),
    weekly_sma_30 DECIMAL(20,8),
    weekly_sma_30_slope_4w_pct DECIMAL(16,8),
    rsi_14 DECIMAL(12,8),
    macd_line DECIMAL(20,8),
    macd_signal DECIMAL(20,8),
    macd_histogram DECIMAL(20,8),
    atr_14 DECIMAL(20,8),
    atr_14_pct DECIMAL(16,8),
    high_52w DECIMAL(20,8),
    low_52w DECIMAL(20,8),
    pct_from_52w_high DECIMAL(16,8),
    pct_above_52w_low DECIMAL(16,8),
    avg_volume_20 DECIMAL(24,4),
    volume_ratio_20 DECIMAL(16,8),
    relative_strength_63 DECIMAL(16,8),
    relative_strength_126 DECIMAL(16,8),
    relative_strength_252 DECIMAL(16,8),
    relative_strength_composite DECIMAL(16,8),
    rs_percentile DECIMAL(12,8),
    history_bars INT NOT NULL,
    weekly_history_bars INT NOT NULL,
    benchmark_code VARCHAR(32),
    calculation_version VARCHAR(32) NOT NULL,
    calculated_at DATETIME(6) NOT NULL,
    PRIMARY KEY (trade_date, symbol, series),
    KEY ix_indicator_symbol_date (symbol, series, trade_date),
    KEY ix_indicator_date_rs (trade_date, rs_percentile),
    KEY ix_indicator_date_score (trade_date, relative_strength_composite)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
