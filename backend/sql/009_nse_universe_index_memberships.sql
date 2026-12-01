-- Current and historical NSE index constituent snapshots sourced via nselib.
-- Append-only snapshots preserve each refresh; no OHLCV or security-master rows are changed.
CREATE TABLE IF NOT EXISTS nse_universe_indices (
    index_code VARCHAR(80) NOT NULL PRIMARY KEY,
    index_name VARCHAR(160) NOT NULL,
    index_category VARCHAR(40) NOT NULL,
    source_name VARCHAR(80) NOT NULL,
    is_active TINYINT NOT NULL DEFAULT 1,
    last_seen_snapshot_date DATE,
    updated_at DATETIME(6) NOT NULL,
    KEY ix_nse_universe_indices_category (index_category, is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS nse_universe_index_memberships (
    snapshot_date DATE NOT NULL,
    index_code VARCHAR(80) NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    series VARCHAR(8) NOT NULL DEFAULT 'EQ',
    company_name VARCHAR(255),
    industry VARCHAR(160),
    isin CHAR(12),
    sector_name VARCHAR(160),
    source_name VARCHAR(80) NOT NULL,
    raw_payload JSON,
    recorded_at DATETIME(6) NOT NULL,
    PRIMARY KEY (snapshot_date, index_code, symbol, series),
    KEY ix_nse_universe_member_symbol (symbol, series, snapshot_date),
    KEY ix_nse_universe_member_sector (sector_name, snapshot_date),
    CONSTRAINT fk_nse_universe_membership_index FOREIGN KEY (index_code)
        REFERENCES nse_universe_indices (index_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS nse_universe_sync_runs (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    snapshot_date DATE NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6),
    status VARCHAR(24) NOT NULL,
    categories_json JSON NOT NULL,
    indices_attempted INT NOT NULL DEFAULT 0,
    indices_loaded INT NOT NULL DEFAULT 0,
    memberships_loaded INT NOT NULL DEFAULT 0,
    universe_symbols_loaded INT NOT NULL DEFAULT 0,
    error_summary LONGTEXT,
    KEY ix_nse_universe_sync_date (snapshot_date, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Daily snapshot of all currently listed NSE EQ securities returned by nselib.
-- Consumers should intersect with recent daily_ohlcv trading activity when they
-- specifically need symbols that actually traded in a selected recent window.
CREATE TABLE IF NOT EXISTS nse_universe_symbols (
    snapshot_date DATE NOT NULL,
    symbol VARCHAR(32) NOT NULL,
    series VARCHAR(8) NOT NULL DEFAULT 'EQ',
    company_name VARCHAR(255),
    isin CHAR(12),
    listing_date DATE,
    face_value VARCHAR(32),
    paid_up_value VARCHAR(32),
    market_lot VARCHAR(32),
    source_name VARCHAR(80) NOT NULL,
    raw_payload JSON,
    recorded_at DATETIME(6) NOT NULL,
    PRIMARY KEY (snapshot_date, symbol, series),
    KEY ix_nse_universe_symbols_latest (symbol, series, snapshot_date),
    KEY ix_nse_universe_symbols_isin (isin)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
