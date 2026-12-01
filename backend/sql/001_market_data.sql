-- MySQL 8.0 schema. Execute in MySQL Workbench against market_intelligence.
CREATE TABLE IF NOT EXISTS raw_bhavcopy (
    trade_date DATE PRIMARY KEY,
    source_format VARCHAR(20) NOT NULL,
    source_name VARCHAR(100) NOT NULL,
    sha256 CHAR(64) NOT NULL,
    raw_csv LONGTEXT NOT NULL,
    downloaded_at DATETIME(6) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS daily_ohlcv (
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    series VARCHAR(8) NOT NULL,
    isin VARCHAR(16),
    open DECIMAL(18,4) NOT NULL,
    high DECIMAL(18,4) NOT NULL,
    low DECIMAL(18,4) NOT NULL,
    close DECIMAL(18,4) NOT NULL,
    last_price DECIMAL(18,4),
    previous_close DECIMAL(18,4),
    volume BIGINT NOT NULL,
    turnover_inr DECIMAL(22,4),
    trades BIGINT,
    source_format VARCHAR(20) NOT NULL,
    ingested_at DATETIME(6) NOT NULL,
    PRIMARY KEY (trade_date, symbol, series),
    KEY ix_daily_ohlcv_symbol_date (symbol, trade_date DESC),
    CONSTRAINT chk_daily_ohlcv_volume CHECK (volume >= 0),
    CONSTRAINT chk_daily_ohlcv_prices CHECK (low <= open AND low <= close AND high >= open AND high >= close AND low <= high)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6),
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    status VARCHAR(20) NOT NULL,
    days_loaded INT NOT NULL DEFAULT 0,
    rows_loaded BIGINT NOT NULL DEFAULT 0,
    days_unavailable INT NOT NULL DEFAULT 0,
    error_summary LONGTEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


CREATE TABLE IF NOT EXISTS data_quality_issues (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    trade_date DATE NOT NULL,
    row_number INT NOT NULL,
    symbol VARCHAR(32),
    series VARCHAR(8),
    reason TEXT NOT NULL,
    raw_row LONGTEXT,
    recorded_at DATETIME(6) NOT NULL,
    KEY ix_quality_date_symbol (trade_date, symbol, series)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
