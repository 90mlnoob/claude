"""Import normalized NSE index OHLC files into MySQL.

This command is intentionally an importer only. Screeners and indicators read
index prices from SQL and never download files themselves.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import (
    BigInteger, Column, Date, DateTime, Integer, JSON, MetaData, Numeric, String, Table, Text,
    insert, update,
)
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.data.bhavcopy import make_engine

metadata = MetaData()
market_indices = Table(
    "market_indices", metadata,
    Column("index_code", String(32), primary_key=True),
    Column("index_name", String(128), nullable=False),
    Column("exchange_code", String(16), nullable=False, default="NSE"),
    Column("is_benchmark", String(1), nullable=False, default="N"),
    Column("created_at", DateTime, nullable=False),
    Column("updated_at", DateTime, nullable=False),
)
index_ohlcv = Table(
    "index_ohlcv", metadata,
    Column("trade_date", Date, primary_key=True),
    Column("index_code", String(32), primary_key=True),
    Column("open", Numeric(18, 4), nullable=False),
    Column("high", Numeric(18, 4), nullable=False),
    Column("low", Numeric(18, 4), nullable=False),
    Column("close", Numeric(18, 4), nullable=False),
    Column("volume", BigInteger),
    Column("turnover_inr", Numeric(22, 4)),
    Column("source_name", String(100)),
    Column("source_sha256", String(64)),
    Column("recorded_at", DateTime, nullable=False),
)
benchmark_runs = Table(
    "benchmark_data_import_runs", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("index_code", String(32), nullable=False),
    Column("source_file", String(255), nullable=False),
    Column("source_sha256", String(64), nullable=False),
    Column("started_at", DateTime, nullable=False),
    Column("finished_at", DateTime),
    Column("status", String(24), nullable=False),
    Column("rows_read", BigInteger, nullable=False, default=0),
    Column("rows_loaded", BigInteger, nullable=False, default=0),
    Column("error_summary", Text),
)
benchmark_source_records = Table(
    "benchmark_data_source_records", metadata,
    Column("import_run_id", BigInteger, primary_key=True),
    Column("source_row_number", Integer, primary_key=True),
    Column("raw_record", JSON, nullable=False),
)


def _norm_key(value: str) -> str:
    return "".join(ch for ch in value.strip().lower() if ch.isalnum())


def _parse_date(value: str) -> date:
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unsupported index date: {value!r}")


def _number(value: str | None, *, required: bool = False) -> Decimal | None:
    if value is None or not value.strip() or value.strip() in {"-", "—", "NA", "N/A"}:
        if required:
            raise ValueError("Missing required numeric field")
        return None
    try:
        return Decimal(value.replace(",", "").replace("₹", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value: {value!r}") from exc


def parse_index_csv(path: str | Path, index_code: str) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    path = Path(path)
    payload = path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    text_payload = payload.decode("utf-8-sig")
    reader = csv.DictReader(text_payload.splitlines())
    if not reader.fieldnames:
        raise ValueError("Index CSV has no header")
    aliases = {
        "date": {"date", "tradedate", "timestamp", "indexdate"},
        "open": {"open", "openindexvalue"},
        "high": {"high", "highindexvalue"},
        "low": {"low", "lowindexvalue"},
        "close": {"close", "closingindexvalue", "indexvalue"},
        "volume": {"volume", "totaltradedquantity", "sharestraded"},
        "turnover": {"turnoverinr", "turnover", "turnovercr", "turnoverrscr"},
    }
    header_map = {_norm_key(header): header for header in reader.fieldnames if header}
    selected: dict[str, str | None] = {}
    for field, candidates in aliases.items():
        selected[field] = next((header_map[key] for key in candidates if key in header_map), None)
    missing = [field for field in ("date", "open", "high", "low", "close") if not selected[field]]
    if missing:
        raise ValueError(f"Index CSV missing required columns: {', '.join(missing)}")

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for row_number, raw in enumerate(reader, start=2):
        try:
            trade_date = _parse_date(raw[selected["date"]] or "")
            opn = _number(raw[selected["open"]], required=True)
            high = _number(raw[selected["high"]], required=True)
            low = _number(raw[selected["low"]], required=True)
            close = _number(raw[selected["close"]], required=True)
            volume = _number(raw[selected["volume"]]) if selected["volume"] else None
            turnover = _number(raw[selected["turnover"]]) if selected["turnover"] else None
            if turnover is not None and selected["turnover"]:
                turnover_header = _norm_key(selected["turnover"])
                if turnover_header.endswith("cr"):
                    turnover *= Decimal("10000000")  # crore rupees to INR
            if min(opn, high, low, close) <= 0 or low > min(opn, close) or high < max(opn, close) or low > high:
                raise ValueError("Invalid index OHLC invariants")
            if volume is not None and volume < 0:
                raise ValueError("Index volume cannot be negative")
            accepted.append({
                "trade_date": trade_date, "index_code": index_code.upper(),
                "open": opn, "high": high, "low": low, "close": close,
                "volume": int(volume) if volume is not None else None,
                "turnover_inr": turnover,
                "source_row_number": row_number,
                "raw_record": {str(k): v for k, v in raw.items()},
            })
        except (ValueError, TypeError) as exc:
            rejected.append({"source_row_number": row_number, "reason": str(exc), "raw_record": raw})
    if not accepted:
        raise ValueError(f"No valid index rows found in {path}")
    return digest, accepted, rejected


def import_index_file(
    engine, path: str | Path, *, index_code: str, index_name: str, is_benchmark: bool = False
) -> dict[str, Any]:
    path = Path(path)
    digest, rows, rejected = parse_index_csv(path, index_code)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    index_values = {
        "index_code": index_code.upper(), "index_name": index_name,
        "exchange_code": "NSE", "is_benchmark": "Y" if is_benchmark else "N",
        "created_at": now, "updated_at": now,
    }
    # Ensure the parent index row exists before creating an audited import run.
    with engine.begin() as conn:
        if conn.dialect.name == "mysql":
            stmt = mysql_insert(market_indices).values(**index_values)
            conn.execute(stmt.on_duplicate_key_update(
                index_name=stmt.inserted.index_name,
                is_benchmark=stmt.inserted.is_benchmark,
                updated_at=stmt.inserted.updated_at,
            ))
        elif conn.dialect.name == "sqlite":
            stmt = sqlite_insert(market_indices).values(**index_values)
            conn.execute(stmt.on_conflict_do_update(
                index_elements=["index_code"],
                set_={"index_name": stmt.excluded.index_name,
                      "is_benchmark": stmt.excluded.is_benchmark,
                      "updated_at": stmt.excluded.updated_at},
            ))
        else:
            conn.execute(insert(market_indices).values(**index_values))
        run_result = conn.execute(insert(benchmark_runs).values(
            index_code=index_code.upper(), source_file=path.name, source_sha256=digest,
            started_at=now, status="RUNNING", rows_read=len(rows) + len(rejected), rows_loaded=0,
        ))
        run_id = run_result.inserted_primary_key[0]

    try:
        with engine.begin() as conn:
            persisted = [
                {key: value for key, value in row.items()
                 if key not in {"source_row_number", "raw_record"}} | {
                    "source_name": path.name, "source_sha256": digest, "recorded_at": now,
                 }
                for row in rows
            ]
            source_records = [
                {"import_run_id": run_id, "source_row_number": row["source_row_number"],
                 "raw_record": row["raw_record"]}
                for row in rows
            ] + [
                {"import_run_id": run_id, "source_row_number": row["source_row_number"],
                 "raw_record": row["raw_record"]}
                for row in rejected
            ]
            if source_records:
                conn.execute(insert(benchmark_source_records), source_records)
            if conn.dialect.name == "mysql":
                stmt = mysql_insert(index_ohlcv).values(persisted)
                conn.execute(stmt.on_duplicate_key_update(**{
                    field: getattr(stmt.inserted, field) for field in
                    ("open", "high", "low", "close", "volume", "turnover_inr", "source_name", "source_sha256", "recorded_at")
                }))
            elif conn.dialect.name == "sqlite":
                stmt = sqlite_insert(index_ohlcv).values(persisted)
                conn.execute(stmt.on_conflict_do_update(
                    index_elements=["trade_date", "index_code"],
                    set_={field: getattr(stmt.excluded, field) for field in
                          ("open", "high", "low", "close", "volume", "turnover_inr", "source_name", "source_sha256", "recorded_at")},
                ))
            else:
                for row in persisted:
                    conn.execute(insert(index_ohlcv).values(**row))
            conn.execute(update(benchmark_runs).where(benchmark_runs.c.id == run_id).values(
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
                status="COMPLETED_WITH_REJECTIONS" if rejected else "COMPLETED",
                rows_loaded=len(persisted),
                error_summary=json.dumps(rejected, default=str)[:60000] if rejected else None,
            ))
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(update(benchmark_runs).where(benchmark_runs.c.id == run_id).values(
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
                status="FAILED", error_summary=str(exc)[:60000],
            ))
        raise
    return {"run_id": run_id, "index_code": index_code.upper(), "rows_loaded": len(rows),
            "rows_rejected": len(rejected), "sha256": digest}


def main() -> None:
    parser = argparse.ArgumentParser(description="Import NSE index OHLCV CSV into SQL")
    parser.add_argument("--file", required=True, help="Downloaded NSE index history CSV")
    parser.add_argument("--index-code", required=True, help="Canonical code, e.g. NIFTY_500")
    parser.add_argument("--index-name", required=True, help='Display name, e.g. "Nifty 500"')
    parser.add_argument("--benchmark", action="store_true", help="Mark as benchmark for RS calculations")
    args = parser.parse_args()
    result = import_index_file(make_engine(), args.file, index_code=args.index_code,
                               index_name=args.index_name, is_benchmark=args.benchmark)
    print(result)


if __name__ == "__main__":
    main()
