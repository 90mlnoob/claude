from pathlib import Path

from sqlalchemy import create_engine, select

from app.data.benchmark_data import (
    benchmark_runs, index_ohlcv, import_index_file, market_indices, metadata,
    parse_index_csv,
)


def test_parse_index_csv_validates_and_keeps_rejected_rows(tmp_path: Path):
    path = tmp_path / "nifty.csv"
    path.write_text(
        "Date,Open,High,Low,Close,Volume\n"
        "17-Nov-2026,25000,25100,24900,25050,100000\n"
        "18-Nov-2026,25100,25000,25200,25150,100000\n",
        encoding="utf-8",
    )
    digest, accepted, rejected = parse_index_csv(path, "NIFTY_500")
    assert len(digest) == 64
    assert len(accepted) == 1
    assert len(rejected) == 1


def test_import_index_file_is_idempotent_on_date_and_index(tmp_path: Path):
    path = tmp_path / "nifty.csv"
    path.write_text(
        "Date,Open,High,Low,Close,Volume\n"
        "17-Nov-2026,25000,25100,24900,25050,100000\n",
        encoding="utf-8",
    )
    engine = create_engine("sqlite:///:memory:")
    metadata.create_all(engine)
    first = import_index_file(engine, path, index_code="NIFTY_500", index_name="Nifty 500", is_benchmark=True)
    second = import_index_file(engine, path, index_code="NIFTY_500", index_name="Nifty 500", is_benchmark=True)
    assert first["rows_loaded"] == 1
    assert second["rows_loaded"] == 1
    with engine.connect() as conn:
        assert len(conn.execute(select(index_ohlcv)).all()) == 1
        assert len(conn.execute(select(market_indices)).all()) == 1
        assert len(conn.execute(select(benchmark_runs)).all()) == 2
