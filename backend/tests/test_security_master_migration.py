from pathlib import Path


def test_security_master_migration_is_additive_and_keeps_ohlcv_immutable():
    migration = Path(__file__).parents[1] / "sql" / "002_security_master_and_events.sql"
    sql = migration.read_text(encoding="utf-8").upper()

    expected_tables = {
        "SECURITIES",
        "SECURITY_LISTINGS",
        "SECURITY_SYMBOL_HISTORY",
        "SECURITY_STATUS_HISTORY",
        "SECURITY_TRADING_RESTRICTIONS",
        "SECURITY_SESSION_OVERRIDES",
        "CORPORATE_ACTIONS",
        "TRADING_CALENDAR",
        "DAILY_OHLCV_LISTING_MAP",
        "ADJUSTED_OHLCV",
        "SECURITY_MASTER_IMPORT_RUNS",
        "SECURITY_MASTER_SOURCE_RECORDS",
    }
    for table in expected_tables:
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql

    assert "ALTER TABLE DAILY_OHLCV" not in sql
    assert "TRUNCATE TABLE DAILY_OHLCV" not in sql
    assert "DELETE FROM DAILY_OHLCV" not in sql
    assert "UPDATE DAILY_OHLCV" not in sql
    assert "DROP TABLE DAILY_OHLCV" not in sql
