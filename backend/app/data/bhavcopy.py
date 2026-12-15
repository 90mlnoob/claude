"""NSE cash-market bhavcopy normalization and SQL-only persistence.

The downloader is the only component allowed to access NSE. All application
analytics consume normalized rows from SQL tables, never source files.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import (
    BigInteger, Column, Date, DateTime, Integer, MetaData, Numeric, String, Table,
    Text, create_engine, delete, select,
)
from sqlalchemy.dialects.mysql import LONGTEXT, insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

metadata = MetaData()

raw_bhavcopy = Table(
    "raw_bhavcopy", metadata,
    Column("trade_date", Date, primary_key=True),
    Column("source_format", String(20), nullable=False),
    Column("source_name", String(100), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("raw_csv", Text().with_variant(LONGTEXT(), "mysql"), nullable=False),
    Column("downloaded_at", DateTime(timezone=False), nullable=False),
)

daily_ohlcv = Table(
    "daily_ohlcv", metadata,
    Column("trade_date", Date, primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("series", String(8), primary_key=True),
    Column("isin", String(16)),
    Column("open", Numeric(18, 4), nullable=False),
    Column("high", Numeric(18, 4), nullable=False),
    Column("low", Numeric(18, 4), nullable=False),
    Column("close", Numeric(18, 4), nullable=False),
    Column("last_price", Numeric(18, 4)),
    Column("previous_close", Numeric(18, 4)),
    Column("volume", BigInteger, nullable=False),
    Column("turnover_inr", Numeric(22, 4)),
    Column("trades", BigInteger),
    Column("source_format", String(20), nullable=False),
    Column("ingested_at", DateTime(timezone=False), nullable=False),
)

data_quality_issues = Table(
    "data_quality_issues", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("trade_date", Date, nullable=False),
    Column("row_number", Integer, nullable=False),
    Column("symbol", String(32)),
    Column("series", String(8)),
    Column("reason", Text, nullable=False),
    Column("raw_row", Text),
    Column("recorded_at", DateTime(timezone=False), nullable=False),
)

ingestion_runs = Table(
    "ingestion_runs", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("started_at", DateTime(timezone=False), nullable=False),
    Column("finished_at", DateTime(timezone=False)),
    Column("start_date", Date, nullable=False),
    Column("end_date", Date, nullable=False),
    Column("status", String(20), nullable=False),
    Column("days_loaded", Integer, nullable=False, default=0),
    Column("rows_loaded", BigInteger, nullable=False, default=0),
    Column("days_unavailable", Integer, nullable=False, default=0),
    Column("error_summary", Text),
)


def _clean(row: dict[str, Any]) -> dict[str, str]:
    return {str(k).strip().upper(): (v or "").strip() for k, v in row.items() if k}


def _decimal(value: str | None) -> Decimal | None:
    if value is None or not str(value).strip():
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value: {value!r}") from exc


def _first(row: dict[str, str], *keys: str) -> str:
    for key in keys:
        if row.get(key):
            return row[key]
    return ""


def _parse_bhavcopy_with_issues(
    csv_text: str, expected_date: date
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse all usable series and isolate malformed rows as quality issues.

    The complete source file is retained separately. A bad non-EQ row must
    never invalidate a valid EQ candle from the same exchange file.
    """
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise ValueError("Bhavcopy CSV has no header")
    headers = {h.strip().upper() for h in reader.fieldnames if h}
    is_udiff = "TRADDT" in headers or "TCKRSYMB" in headers
    fmt = "UDIFF" if is_udiff else "LEGACY"
    output: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    for row_number, original in enumerate(reader, start=2):
        row = _clean(original)
        symbol = _first(row, "TCKRSYMB", "SYMBOL")
        series = _first(row, "SCTYSRS", "SERIES").upper()
        if not symbol or not series:
            continue

        try:
            date_raw = _first(row, "TRADDT", "TIMESTAMP")
            if date_raw:
                try:
                    row_date = datetime.strptime(date_raw[:10], "%Y-%m-%d").date()
                except ValueError:
                    row_date = datetime.strptime(date_raw.strip().title(), "%d-%b-%Y").date()
                if row_date != expected_date:
                    raise ValueError(
                        f"Bhavcopy date mismatch: expected {expected_date}, found {row_date}"
                    )

            opn = _decimal(_first(row, "OPNPRIC", "OPEN"))
            high = _decimal(_first(row, "HGHPRIC", "HGPRIC", "HIGH"))
            low = _decimal(_first(row, "LWPRIC", "LOW"))
            close = _decimal(_first(row, "CLSPRIC", "CLOSE"))
            volume = _decimal(_first(row, "TTLTRADGVOL", "TOTTRDQTY"))
            if None in (opn, high, low, close, volume):
                raise ValueError(f"Missing required OHLCV field for {symbol}")
            if (
                min(opn, high, low, close) <= 0
                or low > min(opn, close)
                or high < max(opn, close)
                or low > high
                or volume < 0
            ):
                raise ValueError(f"Invalid OHLCV invariants for {symbol}")

            output.append({
                "trade_date": expected_date,
                "symbol": symbol,
                "series": series,
                "isin": _first(row, "ISIN"),
                "open": opn,
                "high": high,
                "low": low,
                "close": close,
                "last_price": _decimal(_first(row, "LASTPRIC", "LAST")),
                "previous_close": _decimal(_first(row, "PRVSCLSGPRIC", "PREVCLOSE")),
                "volume": int(volume),
                "turnover_inr": _decimal(_first(row, "TTLTRFVAL", "TOTTRDVAL")),
                "trades": int(_decimal(_first(row, "TtlNbOfTxsExctd", "TOTALTRADES")) or 0) or None,
                "source_format": fmt,
                "ingested_at": now,
            })
        except (ValueError, InvalidOperation) as exc:
            issues.append({
                "trade_date": expected_date,
                "row_number": row_number,
                "symbol": symbol,
                "series": series,
                "reason": str(exc),
                "raw_row": str(original),
                "recorded_at": now,
            })

    return fmt, output, issues


def parse_bhavcopy(csv_text: str, expected_date: date) -> tuple[str, list[dict[str, Any]]]:
    """Parse valid legacy or UDiFF rows; malformed records are isolated.

    Use ``persist_bhavcopy`` when the caller also needs quality-issue records
    written to SQL. This public parser retains its two-value return contract.
    """
    source_format, rows, _issues = _parse_bhavcopy_with_issues(csv_text, expected_date)
    if not rows:
        raise ValueError(f"No valid OHLCV rows parsed for {expected_date}; source format={source_format}")
    return source_format, rows


def make_engine(database_url: str | None = None) -> Engine:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    url = database_url or os.getenv("IMI_DATABASE_URL")
    if not url:
        raise RuntimeError("Set IMI_DATABASE_URL, e.g. mysql+pymysql://user:pass@localhost:3306/market_intelligence")
    return create_engine(url, pool_pre_ping=True, future=True)


def persist_bhavcopy(engine: Engine, trade_date: date, csv_text: str | bytes, source_name: str = "NSE CM bhavcopy via PowerNSE") -> int:
    if isinstance(csv_text, bytes):
        csv_text = csv_text.decode("utf-8-sig")
    digest = hashlib.sha256(csv_text.encode("utf-8")).hexdigest()
    dialect = engine.dialect.name
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # Persist the untouched exchange payload first. Even if parsing fails, the
    # source file remains available in SQL for diagnosis and reprocessing.
    raw_values = {
        "trade_date": trade_date, "source_format": "UNKNOWN",
        "source_name": source_name, "sha256": digest, "raw_csv": csv_text,
        "downloaded_at": now,
    }
    with engine.begin() as conn:
        if dialect == "mysql":
            stmt = mysql_insert(raw_bhavcopy).values(**raw_values)
            conn.execute(stmt.on_duplicate_key_update(
                source_format=stmt.inserted.source_format,
                source_name=stmt.inserted.source_name,
                sha256=stmt.inserted.sha256,
                raw_csv=stmt.inserted.raw_csv,
                downloaded_at=stmt.inserted.downloaded_at,
            ))
        elif dialect == "sqlite":
            stmt = sqlite_insert(raw_bhavcopy).values(**raw_values)
            conn.execute(stmt.on_conflict_do_update(index_elements=["trade_date"], set_={
                "source_format": stmt.excluded.source_format,
                "source_name": stmt.excluded.source_name,
                "sha256": stmt.excluded.sha256,
                "raw_csv": stmt.excluded.raw_csv,
                "downloaded_at": stmt.excluded.downloaded_at,
            }))
        else:
            raise RuntimeError(f"Unsupported SQL dialect: {dialect}; supported: MySQL, SQLite")

    source_format, rows, issues = _parse_bhavcopy_with_issues(csv_text, trade_date)
    with engine.begin() as conn:
        conn.execute(raw_bhavcopy.update().where(
            raw_bhavcopy.c.trade_date == trade_date
        ).values(source_format=source_format))
        # Upsert normalized candles in place. daily_ohlcv is referenced by
        # daily_ohlcv_listing_map, so deleting a session before reinserting it
        # violates the FK and can also discard mapping relationships. Rows
        # absent from a corrected republish are deliberately retained until
        # their dependent listing-map records are reconciled.
        if rows:
            if dialect == "mysql":
                stmt = mysql_insert(daily_ohlcv).values(rows)
                conn.execute(stmt.on_duplicate_key_update(
                    isin=stmt.inserted.isin,
                    open=stmt.inserted.open,
                    high=stmt.inserted.high,
                    low=stmt.inserted.low,
                    close=stmt.inserted.close,
                    last_price=stmt.inserted.last_price,
                    previous_close=stmt.inserted.previous_close,
                    volume=stmt.inserted.volume,
                    turnover_inr=stmt.inserted.turnover_inr,
                    trades=stmt.inserted.trades,
                    source_format=stmt.inserted.source_format,
                    ingested_at=stmt.inserted.ingested_at,
                ))
            elif dialect == "sqlite":
                stmt = sqlite_insert(daily_ohlcv).values(rows)
                conn.execute(stmt.on_conflict_do_update(
                    index_elements=["trade_date", "symbol", "series"],
                    set_={
                        "isin": stmt.excluded.isin,
                        "open": stmt.excluded.open,
                        "high": stmt.excluded.high,
                        "low": stmt.excluded.low,
                        "close": stmt.excluded.close,
                        "last_price": stmt.excluded.last_price,
                        "previous_close": stmt.excluded.previous_close,
                        "volume": stmt.excluded.volume,
                        "turnover_inr": stmt.excluded.turnover_inr,
                        "trades": stmt.excluded.trades,
                        "source_format": stmt.excluded.source_format,
                        "ingested_at": stmt.excluded.ingested_at,
                    },
                ))
            else:
                raise RuntimeError(f"Unsupported SQL dialect: {dialect}; supported: MySQL, SQLite")

        # Quality issues are session-scoped diagnostics and can be replaced
        # safely because no downstream table references their generated IDs.
        conn.execute(delete(data_quality_issues).where(
            data_quality_issues.c.trade_date == trade_date
        ))
        if issues:
            conn.execute(data_quality_issues.insert(), issues)
    if not rows:
        raise ValueError(
            f"No valid OHLCV rows parsed for {trade_date}; raw file and quality issues were retained in SQL"
        )
    return len(rows)


_POWERNSE_DOWNLOADER = None


def download_bhavcopy(trade_date: date) -> str:
    """Download an NSE cash bhavcopy with PowerNSE and return the CSV text.

    PowerNSE stages the exchange archive locally. The ingestion pipeline then
    stores both the source CSV and normalized rows in SQL. Downstream analytics
    never read the staging directory.
    """
    global _POWERNSE_DOWNLOADER
    try:
        from powernse import BhavcopyDownloader
    except ImportError as exc:
        raise RuntimeError("Install the optional data dependency: pip install -e '.[data]'") from exc

    from pathlib import Path
    project_root = Path(__file__).resolve().parents[3]
    configured_root = Path(os.getenv("IMI_POWERNSE_STAGING_DIR", "data/powernse"))
    staging_root = configured_root if configured_root.is_absolute() else project_root / configured_root
    staging_root.mkdir(parents=True, exist_ok=True)
    if _POWERNSE_DOWNLOADER is None:
        _POWERNSE_DOWNLOADER = BhavcopyDownloader(str(staging_root))

    _POWERNSE_DOWNLOADER.download_range(trade_date, trade_date)
    expected = staging_root / "raw" / "bhavcopy" / str(trade_date.year) / f"{trade_date.isoformat()}.csv"
    if not expected.is_file():
        raise FileNotFoundError(f"PowerNSE did not produce the expected bhavcopy: {expected}")
    return expected.read_text(encoding="utf-8-sig")


def run_range(engine: Engine, start: date, end: date, *, downloader=download_bhavcopy) -> dict[str, Any]:
    if end < start:
        raise ValueError("end date must be on or after start date")
    metadata.create_all(engine)
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as conn:
        run_id = conn.execute(ingestion_runs.insert().values(
            started_at=started, start_date=start, end_date=end, status="running",
            days_loaded=0, rows_loaded=0, days_unavailable=0,
        )).inserted_primary_key[0]
    loaded_days = rows = unavailable = 0
    errors: list[str] = []
    current = start
    try:
        while current <= end:
            if current.weekday() < 5:
                try:
                    raw = downloader(current)
                except Exception as exc:
                    if isinstance(exc, RuntimeError) and "Install the optional data dependency" in str(exc):
                        raise
                    # NSE holidays and unpublished dates are expected gaps; retain the reason for audit.
                    unavailable += 1
                    errors.append(f"{current.isoformat()}: {type(exc).__name__}: {exc}")
                else:
                    # Parsing/database errors are fatal; never disguise a broken load as a holiday.
                    count = persist_bhavcopy(engine, current, raw)
                    loaded_days += 1
                    rows += count
            current += timedelta(days=1)
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(ingestion_runs.update().where(ingestion_runs.c.id == run_id).values(
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None), status="failed", days_loaded=loaded_days,
                rows_loaded=rows, days_unavailable=unavailable,
                error_summary=("\n".join(errors + [f"FATAL: {type(exc).__name__}: {exc}"]))[:20000],
            ))
        raise
    status = "completed_with_gaps" if errors else "completed"
    with engine.begin() as conn:
        conn.execute(ingestion_runs.update().where(ingestion_runs.c.id == run_id).values(
            finished_at=datetime.now(timezone.utc).replace(tzinfo=None), status=status, days_loaded=loaded_days,
            rows_loaded=rows, days_unavailable=unavailable, error_summary="\n".join(errors)[:20000] or None,
        ))
    return {"run_id": run_id, "status": status, "days_loaded": loaded_days,
            "rows_loaded": rows, "days_unavailable": unavailable, "errors": errors}


def latest_market_date(engine: Engine) -> date | None:
    with engine.connect() as conn:
        return conn.execute(select(daily_ohlcv.c.trade_date).order_by(daily_ohlcv.c.trade_date.desc()).limit(1)).scalar_one_or_none()
