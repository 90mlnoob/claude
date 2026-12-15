-- Widen index identifiers so long official NSE index names can be stored
-- consistently in the catalog, OHLCV history, and import audit table.
-- MySQL 8.0; existing rows and primary keys are preserved.
ALTER TABLE market_indices
    MODIFY COLUMN index_code VARCHAR(64) NOT NULL;

ALTER TABLE index_ohlcv
    MODIFY COLUMN index_code VARCHAR(64) NOT NULL;

ALTER TABLE benchmark_data_import_runs
    MODIFY COLUMN index_code VARCHAR(64) NOT NULL;
