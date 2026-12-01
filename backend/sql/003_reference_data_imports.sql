-- Additive migration 003: provenance for surveillance, corporate-action,
-- symbol-change and exchange-calendar imports. Does not alter daily_ohlcv.

CREATE TABLE IF NOT EXISTS reference_data_import_runs (
    import_run_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    source_kind VARCHAR(32) NOT NULL,
    source_name VARCHAR(64) NOT NULL,
    source_file VARCHAR(255),
    source_sha256 CHAR(64) NOT NULL,
    effective_date DATE,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6),
    status VARCHAR(20) NOT NULL,
    rows_read BIGINT NOT NULL DEFAULT 0,
    rows_imported BIGINT NOT NULL DEFAULT 0,
    rows_rejected BIGINT NOT NULL DEFAULT 0,
    error_summary LONGTEXT,
    UNIQUE KEY uq_reference_import_kind_hash (source_kind, source_sha256),
    KEY ix_reference_import_kind_date (source_kind, effective_date, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS reference_data_source_records (
    import_run_id BIGINT NOT NULL,
    source_row_number INT NOT NULL,
    row_outcome VARCHAR(16) NOT NULL,
    rejection_reason VARCHAR(1000),
    raw_record JSON NOT NULL,
    recorded_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (import_run_id, source_row_number),
    KEY ix_reference_source_outcome (import_run_id, row_outcome),
    CONSTRAINT fk_reference_source_run FOREIGN KEY (import_run_id)
        REFERENCES reference_data_import_runs (import_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
