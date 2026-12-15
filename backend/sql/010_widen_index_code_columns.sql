-- Widen index identifiers so long official NSE index names can be stored
-- consistently in the catalog, OHLCV history, and import audit table.
-- MySQL 8.0; existing rows, primary keys, and secondary indexes are preserved.
-- The two foreign keys are temporarily dropped because MySQL requires the
-- parent and child columns to be altered together. They are then recreated
-- with their original default RESTRICT behavior.

ALTER TABLE index_ohlcv
    DROP FOREIGN KEY fk_index_ohlcv_index;

ALTER TABLE benchmark_data_import_runs
    DROP FOREIGN KEY fk_benchmark_run_index;

ALTER TABLE market_indices
    MODIFY COLUMN index_code VARCHAR(64) NOT NULL;

ALTER TABLE index_ohlcv
    MODIFY COLUMN index_code VARCHAR(64) NOT NULL;

ALTER TABLE benchmark_data_import_runs
    MODIFY COLUMN index_code VARCHAR(64) NOT NULL;

ALTER TABLE index_ohlcv
    ADD CONSTRAINT fk_index_ohlcv_index
    FOREIGN KEY (index_code)
    REFERENCES market_indices (index_code);

ALTER TABLE benchmark_data_import_runs
    ADD CONSTRAINT fk_benchmark_run_index
    FOREIGN KEY (index_code)
    REFERENCES market_indices (index_code);
