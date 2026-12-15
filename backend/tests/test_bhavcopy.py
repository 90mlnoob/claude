from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, select, func

from app.data.bhavcopy import daily_ohlcv, metadata, parse_bhavcopy, persist_bhavcopy


def test_parse_legacy_bhavcopy_retains_all_series():
    raw = """SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TOTALTRADES,ISIN,TIMESTAMP
RELIANCE,EQ,100,110,99,108,108,101,1000,105000,50,INE002A01018,17-Nov-2026
RELIANCE,BE,100,110,99,108,108,101,1000,105000,50,INE002A01018,17-Nov-2026
"""
    fmt, rows = parse_bhavcopy(raw, date(2026, 11, 17))
    assert fmt == "LEGACY"
    assert len(rows) == 2
    assert {row["series"] for row in rows} == {"EQ", "BE"}
    assert rows[0]["symbol"] == "RELIANCE"
    assert rows[0]["volume"] == 1000
    assert rows[0]["close"] == Decimal("108")


def test_parse_udiff_bhavcopy():
    raw = """TradDt,BizDt,Sgmt,FinInstrmTp,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd
2026-11-17,2026-11-17,CM,STK,INE002A01018,RELIANCE,EQ,100,110,99,108,108,101,1000,105000,50
"""
    fmt, rows = parse_bhavcopy(raw, date(2026, 11, 17))
    assert fmt == "UDIFF"
    assert len(rows) == 1
    assert rows[0]["high"] == Decimal("110")
    assert rows[0]["turnover_inr"] == Decimal("105000")


def test_persist_is_idempotent_and_raw_is_retained():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    metadata.create_all(engine)
    raw = """SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP
RELIANCE,EQ,100,110,99,108,1000,17-Nov-2026
"""
    assert persist_bhavcopy(engine, date(2026, 11, 17), raw) == 1
    assert persist_bhavcopy(engine, date(2026, 11, 17), raw) == 1
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(daily_ohlcv)).scalar_one() == 1
        assert conn.execute(select(func.count()).select_from(__import__('app.data.bhavcopy', fromlist=['raw_bhavcopy']).raw_bhavcopy)).scalar_one() == 1


def test_repository_reads_only_from_sql():
    from app.data.repository import MarketDataRepository
    engine = create_engine("sqlite+pysqlite:///:memory:")
    metadata.create_all(engine)
    raw = """SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP
RELIANCE,EQ,100,110,99,108,1000,17-Nov-2026
"""
    persist_bhavcopy(engine, date(2026, 11, 17), raw)
    repo = MarketDataRepository(engine)
    bars = repo.history("reliance", series="EQ")
    assert len(bars) == 1
    assert bars[0]["close"] == Decimal("108.0000")
    assert repo.latest_session() == date(2026, 11, 17)


def test_mysql_upsert_statement_compiles_for_mysql8():
    from sqlalchemy.dialects import mysql
    from sqlalchemy.dialects.mysql import insert as mysql_insert
    from app.data.bhavcopy import raw_bhavcopy

    stmt = mysql_insert(raw_bhavcopy).values(
        trade_date=date(2026, 11, 17), source_format="UDIFF", source_name="PowerNSE",
        sha256="a" * 64, raw_csv="csv", downloaded_at=__import__("datetime").datetime(2026, 11, 17),
    )
    stmt = stmt.on_duplicate_key_update(
        source_format=stmt.inserted.source_format,
        sha256=stmt.inserted.sha256,
        raw_csv=stmt.inserted.raw_csv,
    )
    compiled = str(stmt.compile(dialect=mysql.dialect()))
    assert "ON DUPLICATE KEY UPDATE" in compiled
    assert "raw_csv" in compiled


def test_powernse_adapter_stages_and_returns_daily_csv(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace
    from app.data import bhavcopy

    class FakeDownloader:
        def __init__(self, root):
            self.root = __import__("pathlib").Path(root)

        def download_range(self, start, end):
            assert start == end == date(2026, 11, 17)
            target = self.root / "raw" / "bhavcopy" / "2026" / "2026-11-17.csv"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP\n", encoding="utf-8")

    monkeypatch.setitem(sys.modules, "powernse", SimpleNamespace(BhavcopyDownloader=FakeDownloader))
    monkeypatch.setenv("IMI_POWERNSE_STAGING_DIR", str(tmp_path))
    monkeypatch.setattr(bhavcopy, "_POWERNSE_DOWNLOADER", None)
    result = bhavcopy.download_bhavcopy(date(2026, 11, 17))
    assert result.startswith("SYMBOL,SERIES")


def test_udiff_invalid_t0_row_does_not_block_valid_eq_and_is_audited():
    from app.data.bhavcopy import data_quality_issues, raw_bhavcopy

    raw = """TradDt,BizDt,Sgmt,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd
2025-09-19,2025-09-19,CM,STK,10666,INE160A01022,PNB,EQ,112.50,114.30,111.86,113.30,113.35,111.86,27593935,3131937636.80,93151
2025-09-19,2025-09-19,CM,STK,757277,INE160A01022,PNB,T0,114.00,114.00,114.00,113.30,114.00,111.86,1,114.00,1
"""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    metadata.create_all(engine)

    assert persist_bhavcopy(engine, date(2025, 9, 19), raw) == 1
    with engine.connect() as conn:
        bars = conn.execute(select(daily_ohlcv)).mappings().all()
        issues = conn.execute(select(data_quality_issues)).mappings().all()
        raw_files = conn.execute(select(raw_bhavcopy)).mappings().all()

    assert len(bars) == 1
    assert bars[0]["symbol"] == "PNB"
    assert bars[0]["series"] == "EQ"
    assert bars[0]["close"] == Decimal("113.3000")
    assert len(issues) == 1
    assert issues[0]["symbol"] == "PNB"
    assert issues[0]["series"] == "T0"
    assert "Invalid OHLCV invariants" in issues[0]["reason"]
    assert len(raw_files) == 1
    assert "757277" in raw_files[0]["raw_csv"]



def test_all_invalid_file_is_still_retained_with_quality_issue():
    import pytest
    from app.data.bhavcopy import data_quality_issues, raw_bhavcopy

    raw = """TradDt,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol
2025-09-19,PNB,T0,114,114,114,113.30,1
"""
    engine = create_engine("sqlite+pysqlite:///:memory:")
    metadata.create_all(engine)
    with pytest.raises(ValueError, match="raw file and quality issues were retained"):
        persist_bhavcopy(engine, date(2025, 9, 19), raw)
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(raw_bhavcopy)).scalar_one() == 1
        assert conn.execute(select(func.count()).select_from(data_quality_issues)).scalar_one() == 1


def test_persist_upserts_ohlcv_without_breaking_listing_map_foreign_key():
    from sqlalchemy import event, text

    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE daily_ohlcv_listing_map (
                trade_date DATE NOT NULL,
                symbol VARCHAR(32) NOT NULL,
                series VARCHAR(8) NOT NULL,
                listing_id INTEGER NOT NULL,
                PRIMARY KEY (trade_date, symbol, series),
                FOREIGN KEY (trade_date, symbol, series)
                    REFERENCES daily_ohlcv (trade_date, symbol, series)
            )
        """))

    first = """SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP
RELIANCE,EQ,100,110,99,108,1000,17-Nov-2026
"""
    corrected = """SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,TOTTRDQTY,TIMESTAMP
RELIANCE,EQ,100,112,99,111,1200,17-Nov-2026
"""

    assert persist_bhavcopy(engine, date(2026, 11, 17), first) == 1
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO daily_ohlcv_listing_map
                (trade_date, symbol, series, listing_id)
            VALUES ('2026-11-17', 'RELIANCE', 'EQ', 42)
        """))

    # Re-ingesting a corrected bhavcopy updates the existing parent row in
    # place, preserving the dependent listing-map row and FK relationship.
    assert persist_bhavcopy(engine, date(2026, 11, 17), corrected) == 1
    with engine.connect() as conn:
        bar = conn.execute(select(daily_ohlcv)).mappings().one()
        mapping = conn.execute(text(
            "SELECT listing_id FROM daily_ohlcv_listing_map"
        )).scalar_one()

    assert bar["close"] == Decimal("111.0000")
    assert bar["volume"] == 1200
    assert mapping == 42
