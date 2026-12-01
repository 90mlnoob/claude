-- Additive MySQL 8.0 migration.
-- This migration does NOT alter or delete existing daily_ohlcv rows.
-- Run once in MySQL Workbench after 001_market_data.sql has been applied.

CREATE TABLE IF NOT EXISTS securities (
    security_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    security_type VARCHAR(32) NOT NULL DEFAULT 'EQUITY',
    security_name VARCHAR(255) NOT NULL,
    primary_isin CHAR(12),
    issuer_name VARCHAR(255),
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    KEY ix_securities_isin (primary_isin),
    KEY ix_securities_name (security_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS security_listings (
    listing_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    security_id BIGINT NOT NULL,
    exchange_code VARCHAR(16) NOT NULL DEFAULT 'NSE',
    segment_code VARCHAR(16) NOT NULL DEFAULT 'CM',
    symbol VARCHAR(32) NOT NULL,
    series VARCHAR(8) NOT NULL,
    isin CHAR(12),
    exchange_instrument_id VARCHAR(32),
    listing_date DATE,
    delisting_date DATE,
    valid_from DATE NOT NULL,
    valid_to DATE,
    listing_status VARCHAR(24) NOT NULL DEFAULT 'ACTIVE',
    market_board VARCHAR(24) NOT NULL DEFAULT 'MAINBOARD',
    source_name VARCHAR(64),
    source_reference VARCHAR(255),
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_listing_version (exchange_code, segment_code, symbol, series, valid_from),
    KEY ix_listing_security_dates (security_id, valid_from, valid_to),
    KEY ix_listing_isin (isin),
    KEY ix_listing_symbol_series (exchange_code, symbol, series),
    KEY ix_listing_instrument (exchange_code, exchange_instrument_id),
    CONSTRAINT fk_listing_security FOREIGN KEY (security_id)
        REFERENCES securities (security_id),
    CONSTRAINT chk_listing_dates CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CONSTRAINT chk_listing_delisted CHECK (delisting_date IS NULL OR listing_date IS NULL OR delisting_date >= listing_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS security_symbol_history (
    symbol_history_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    listing_id BIGINT NOT NULL,
    old_symbol VARCHAR(32) NOT NULL,
    new_symbol VARCHAR(32) NOT NULL,
    effective_date DATE NOT NULL,
    reason VARCHAR(255),
    source_name VARCHAR(64),
    source_reference VARCHAR(255),
    source_payload JSON,
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_symbol_change (listing_id, effective_date, old_symbol, new_symbol),
    KEY ix_symbol_history_effective (effective_date, old_symbol, new_symbol),
    CONSTRAINT fk_symbol_history_listing FOREIGN KEY (listing_id)
        REFERENCES security_listings (listing_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS security_status_history (
    status_history_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    listing_id BIGINT NOT NULL,
    status_code VARCHAR(32) NOT NULL,
    surveillance_framework VARCHAR(24),
    surveillance_stage VARCHAR(24),
    effective_from DATE NOT NULL,
    effective_to DATE,
    reason VARCHAR(500),
    source_name VARCHAR(64),
    source_reference VARCHAR(255),
    source_payload JSON,
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    KEY ix_status_listing_period (listing_id, effective_from, effective_to),
    KEY ix_status_code_period (status_code, effective_from, effective_to),
    CONSTRAINT fk_status_history_listing FOREIGN KEY (listing_id)
        REFERENCES security_listings (listing_id),
    CONSTRAINT chk_status_dates CHECK (effective_to IS NULL OR effective_to >= effective_from)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS security_trading_restrictions (
    restriction_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    listing_id BIGINT NOT NULL,
    restriction_type VARCHAR(32) NOT NULL,
    framework VARCHAR(24),
    stage VARCHAR(24),
    effective_from DATE NOT NULL,
    effective_to DATE,
    trading_frequency VARCHAR(32),
    allowed_weekday_iso TINYINT,
    notes VARCHAR(1000),
    source_name VARCHAR(64),
    source_reference VARCHAR(255),
    source_payload JSON,
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    KEY ix_restriction_listing_period (listing_id, effective_from, effective_to),
    KEY ix_restriction_type_period (restriction_type, effective_from, effective_to),
    CONSTRAINT fk_restriction_listing FOREIGN KEY (listing_id)
        REFERENCES security_listings (listing_id),
    CONSTRAINT chk_restriction_dates CHECK (effective_to IS NULL OR effective_to >= effective_from),
    CONSTRAINT chk_allowed_weekday CHECK (allowed_weekday_iso IS NULL OR allowed_weekday_iso BETWEEN 1 AND 7)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS security_session_overrides (
    listing_id BIGINT NOT NULL,
    session_date DATE NOT NULL,
    is_tradable BOOLEAN NOT NULL,
    reason VARCHAR(500),
    source_name VARCHAR(64),
    source_reference VARCHAR(255),
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (listing_id, session_date),
    CONSTRAINT fk_session_override_listing FOREIGN KEY (listing_id)
        REFERENCES security_listings (listing_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS corporate_actions (
    corporate_action_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    security_id BIGINT NOT NULL,
    listing_id BIGINT,
    action_type VARCHAR(32) NOT NULL,
    announcement_date DATE,
    ex_date DATE,
    record_date DATE,
    effective_date DATE,
    ratio_numerator DECIMAL(20,8),
    ratio_denominator DECIMAL(20,8),
    cash_amount DECIMAL(20,8),
    currency CHAR(3) NOT NULL DEFAULT 'INR',
    action_status VARCHAR(24) NOT NULL DEFAULT 'CONFIRMED',
    adjustment_policy VARCHAR(24) NOT NULL DEFAULT 'REVIEW_REQUIRED',
    source_name VARCHAR(64) NOT NULL,
    source_action_id VARCHAR(128),
    source_reference VARCHAR(255),
    source_payload JSON,
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_corporate_action_source (source_name, source_action_id),
    KEY ix_corporate_action_security_date (security_id, ex_date, effective_date),
    KEY ix_corporate_action_listing_date (listing_id, ex_date),
    CONSTRAINT fk_corporate_action_security FOREIGN KEY (security_id)
        REFERENCES securities (security_id),
    CONSTRAINT fk_corporate_action_listing FOREIGN KEY (listing_id)
        REFERENCES security_listings (listing_id),
    CONSTRAINT chk_corporate_action_ratio CHECK (
        (ratio_numerator IS NULL AND ratio_denominator IS NULL)
        OR (ratio_numerator > 0 AND ratio_denominator > 0)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS trading_calendar (
    exchange_code VARCHAR(16) NOT NULL,
    session_date DATE NOT NULL,
    session_status VARCHAR(24) NOT NULL,
    session_type VARCHAR(24) NOT NULL DEFAULT 'REGULAR',
    market_open TIME,
    market_close TIME,
    source_name VARCHAR(64),
    source_reference VARCHAR(255),
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (exchange_code, session_date),
    KEY ix_calendar_date_status (session_date, session_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Maps existing normalized bars to a dated listing identity without changing
-- the existing daily_ohlcv primary key or rewriting the 14-month history.
CREATE TABLE IF NOT EXISTS daily_ohlcv_listing_map (
    trade_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    series VARCHAR(8) NOT NULL,
    listing_id BIGINT NOT NULL,
    mapping_method VARCHAR(24) NOT NULL,
    mapping_confidence DECIMAL(5,4) NOT NULL DEFAULT 1.0000,
    mapped_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (trade_date, symbol, series),
    KEY ix_bar_listing_map_listing_date (listing_id, trade_date),
    CONSTRAINT fk_bar_map_daily_ohlcv FOREIGN KEY (trade_date, symbol, series)
        REFERENCES daily_ohlcv (trade_date, symbol, series),
    CONSTRAINT fk_bar_map_listing FOREIGN KEY (listing_id)
        REFERENCES security_listings (listing_id),
    CONSTRAINT chk_bar_map_confidence CHECK (mapping_confidence BETWEEN 0 AND 1)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS adjusted_ohlcv (
    trade_date DATE NOT NULL,
    listing_id BIGINT NOT NULL,
    adjustment_basis VARCHAR(24) NOT NULL,
    open DECIMAL(20,8) NOT NULL,
    high DECIMAL(20,8) NOT NULL,
    low DECIMAL(20,8) NOT NULL,
    close DECIMAL(20,8) NOT NULL,
    volume BIGINT NOT NULL,
    adjustment_factor DECIMAL(24,12) NOT NULL,
    adjustment_version VARCHAR(32) NOT NULL,
    calculated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (trade_date, listing_id, adjustment_basis),
    KEY ix_adjusted_ohlcv_listing_basis (listing_id, adjustment_basis, trade_date),
    CONSTRAINT fk_adjusted_ohlcv_listing FOREIGN KEY (listing_id)
        REFERENCES security_listings (listing_id),
    CONSTRAINT chk_adjusted_ohlcv_prices CHECK (
        low > 0 AND low <= open AND low <= close
        AND high >= open AND high >= close AND low <= high
    ),
    CONSTRAINT chk_adjusted_ohlcv_volume CHECK (volume >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS security_master_import_runs (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    source_name VARCHAR(64) NOT NULL,
    source_file VARCHAR(255),
    source_sha256 CHAR(64),
    effective_date DATE NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6),
    status VARCHAR(20) NOT NULL,
    rows_read BIGINT NOT NULL DEFAULT 0,
    rows_inserted BIGINT NOT NULL DEFAULT 0,
    rows_updated BIGINT NOT NULL DEFAULT 0,
    rows_rejected BIGINT NOT NULL DEFAULT 0,
    error_summary LONGTEXT,
    KEY ix_security_master_run_date (effective_date, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS security_master_source_records (
    import_run_id BIGINT NOT NULL,
    source_row_number INT NOT NULL,
    source_key VARCHAR(128),
    raw_record JSON NOT NULL,
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (import_run_id, source_row_number),
    KEY ix_security_master_source_key (source_key),
    CONSTRAINT fk_security_master_source_run FOREIGN KEY (import_run_id)
        REFERENCES security_master_import_runs (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
