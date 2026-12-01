"""Import an NSE cash-market security-master CSV/GZIP into the normalized SQL tables.

The source file is supplied by the operator after downloading it from NSE's
All Reports page. This keeps acquisition separate from parsing and persistence,
and avoids relying on undocumented NSE website endpoints.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import Engine, text

from app.data.bhavcopy import make_engine


@dataclass(frozen=True)
class SecurityMasterRow:
    row_number: int
    raw: dict[str, str]
    symbol: str
    series: str
    isin: str
    security_name: str
    instrument_id: str | None
    instrument_type: str | None
    listing_date: date | None


ALIASES: dict[str, tuple[str, ...]] = {
    "symbol": ("TCKRSYMB", "SYMBOL", "TRADINGSYMBOL", "TICKERSYMBOL"),
    "series": ("SCTYSRS", "SERIES", "SECURITYSERIES", "SECURITIESERIES"),
    "isin": ("ISIN", "ISINNUMBER", "ISINCODE"),
    "name": ("FININSTRMNM", "NAMEOFCOMPANY", "COMPANYNAME", "SECURITYNAME", "INSTRUMENTNAME", "ISSUERNAME", "NAME"),
    "instrument_id": ("FININSTRMID", "SECURITYCODE", "INSTRUMENTID", "TOKEN", "NSECODE"),
    "instrument_type": ("FININSTRMTP", "INSTRUMENTTYPE", "INSTRUMENTCATEGORY", "TYPE"),
    "listing_date": ("LISTGDT", "LSTGDT", "LISTINGDATE", "LISTDATE", "DATEOFLISTING"),
    "security_type_flag": ("SCTYTPFLG",),
    "delete_flag": ("DELFLG",),
    "issuer": ("ISSUERNAME", "NAMEOFISSUER"),
}


def _norm_header(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.strip().upper())


def _date_value(value: str | None) -> date | None:
    if not value or not value.strip():
        return None
    raw = value.strip()
    if raw == "0":
        return None
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y%m%d"):
        try:
            return datetime.strptime(raw[:10] if fmt == "%Y-%m-%d" else raw, fmt).date()
        except ValueError:
            continue
    # NSE MII files encode listing dates as Unix epoch seconds (occasionally
    # milliseconds). Interpret them in UTC to keep imports deterministic.
    if raw.isdigit() and len(raw) in {9, 10, 13}:
        try:
            timestamp = int(raw) / (1000 if len(raw) == 13 else 1)
            return datetime.fromtimestamp(timestamp, tz=timezone.utc).date()
        except (OverflowError, OSError, ValueError):
            return None
    return None


def _read_text(path: Path) -> str:
    opener = gzip.open if path.suffix.lower() == ".gz" else open
    try:
        with opener(path, "rt", encoding="utf-8-sig", newline="") as handle:
            return handle.read()
    except UnicodeDecodeError:
        with opener(path, "rt", encoding="cp1252", newline="") as handle:
            return handle.read()


def parse_security_master(path: str | Path) -> tuple[str, str, list[SecurityMasterRow], list[dict[str, Any]]]:
    """Return source format, SHA-256, parsed equity rows and rejected-row details."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(file_path)
    raw_bytes = file_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    content = _read_text(file_path)
    sample = content[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;|\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(content), dialect=dialect)
    if not reader.fieldnames:
        raise ValueError("Security-master file has no header")

    header_lookup = {_norm_header(h): h for h in reader.fieldnames if h}
    resolved = {
        field: next((header_lookup[a] for a in aliases if a in header_lookup), None)
        for field, aliases in ALIASES.items()
    }
    missing = [field for field in ("symbol", "series", "isin", "name") if not resolved[field]]
    if missing:
        raise ValueError(
            "Unsupported NSE security-master headers. Missing fields: "
            + ", ".join(missing)
            + f". Found headers: {reader.fieldnames}"
        )

    fmt = "NSE_MII_CM" if any(resolved[k] for k in ("instrument_id", "instrument_type", "security_type_flag", "delete_flag")) else "NSE_TRADABLE_EQUITY_CSV"
    parsed: list[SecurityMasterRow] = []
    rejected: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for row_number, original in enumerate(reader, start=1):
        raw = {str(k).strip(): (v or "").strip() for k, v in original.items() if k}
        get = lambda key: (raw.get(resolved[key], "") if resolved[key] else "").strip()
        symbol, series, isin, name = get("symbol").upper(), get("series").upper(), get("isin").upper(), get("name")
        instrument_type = get("instrument_type").upper() or None
        instrument_id = get("instrument_id") or None
        security_type_flag = get("security_type_flag").upper()
        delete_flag = get("delete_flag").upper()

        # MII CM snapshots include deleted instruments and non-equity types
        # (including ETFs). Preserve their raw source rows, but only import
        # active ordinary-equity records into the equity security master.
        if delete_flag == "Y":
            rejected.append({"row_number": row_number, "reason": "Deleted instrument (DelFlg=Y)", "raw": raw})
            continue
        if security_type_flag and security_type_flag != "0":
            rejected.append({"row_number": row_number, "reason": f"Non-equity security type flag: {security_type_flag}", "raw": raw})
            continue
        if instrument_type and instrument_type not in {"STK", "EQ", "EQUITY"}:
            rejected.append({"row_number": row_number, "reason": f"Non-equity instrument type: {instrument_type}", "raw": raw})
            continue
        if not all((symbol, series, isin, name)):
            rejected.append({"row_number": row_number, "reason": "Missing symbol, series, ISIN or security name", "raw": raw})
            continue
        if len(isin) != 12:
            rejected.append({"row_number": row_number, "reason": f"Invalid ISIN length: {isin}", "raw": raw})
            continue
        key = (symbol, series)
        if key in seen:
            rejected.append({"row_number": row_number, "reason": f"Duplicate symbol/series in source: {symbol}/{series}", "raw": raw})
            continue
        seen.add(key)
        parsed.append(SecurityMasterRow(
            row_number=row_number,
            raw=raw,
            symbol=symbol,
            series=series,
            isin=isin,
            security_name=name,
            instrument_id=instrument_id,
            instrument_type=instrument_type,
            listing_date=_date_value(get("listing_date")),
        ))
    if not parsed:
        raise ValueError("No valid equity listings found in source file")
    return fmt, sha256, parsed, rejected


def _first_bar_date(conn, symbol: str, series: str, isin: str, fallback: date) -> date:
    # Prefer bars carrying the same ISIN so a reused ticker cannot inherit the
    # previous issuer's history. Only use symbol/series fallback when all bars
    # for that key have NULL ISIN.
    exact = conn.execute(text("""
        SELECT MIN(trade_date) FROM daily_ohlcv
        WHERE symbol = :symbol AND series = :series AND isin = :isin
    """), {"symbol": symbol, "series": series, "isin": isin}).scalar_one_or_none()
    if exact:
        return exact
    identified = conn.execute(text("""
        SELECT COUNT(*) FROM daily_ohlcv
        WHERE symbol = :symbol AND series = :series AND isin IS NOT NULL
    """), {"symbol": symbol, "series": series}).scalar_one()
    if int(identified) == 0:
        unverified = conn.execute(text("""
            SELECT MIN(trade_date) FROM daily_ohlcv
            WHERE symbol = :symbol AND series = :series
        """), {"symbol": symbol, "series": series}).scalar_one_or_none()
        if unverified:
            return unverified
    return fallback


def _insert_symbol_history(conn, listing_id: int, old_symbol: str, new_symbol: str,
                           effective_date: date, isin: str, source_ref: str) -> None:
    conn.execute(text("""
        INSERT INTO security_symbol_history
            (listing_id, old_symbol, new_symbol, effective_date, reason,
             source_name, source_reference, source_payload)
        VALUES
            (:listing_id, :old_symbol, :new_symbol, :effective_date, :reason,
             'NSE_MII_CM', :source_reference, :source_payload)
        ON DUPLICATE KEY UPDATE reason = VALUES(reason)
    """), {
        "listing_id": listing_id,
        "old_symbol": old_symbol,
        "new_symbol": new_symbol,
        "effective_date": effective_date,
        "reason": "Symbol change inferred from successive NSE security-master snapshots; verify against NSE symbol-change notice",
        "source_reference": source_ref,
        "source_payload": json.dumps({"isin": isin, "old_symbol": old_symbol, "new_symbol": new_symbol}),
    })


def import_security_master(
    engine: Engine,
    file_path: str | Path,
    effective_date: date,
    market_board: str = "MAINBOARD",
    map_existing_bars: bool = True,
) -> dict[str, Any]:
    """Import one official NSE security-master snapshot idempotently."""
    path = Path(file_path)
    source_format, sha256, rows, rejected = parse_security_master(path)
    source_name = "NSE_MII_CM" if source_format == "NSE_MII_CM" else "NSE_SECURITIES_AVAILABLE"
    source_ref = path.name
    started = datetime.now(timezone.utc).replace(tzinfo=None)

    with engine.begin() as conn:
        run_id = conn.execute(text("""
            INSERT INTO security_master_import_runs
                (source_name, source_file, source_sha256, effective_date,
                 started_at, status, rows_read)
            VALUES (:source_name, :source_file, :sha256, :effective_date,
                    :started_at, 'RUNNING', :rows_read)
        """), {
            "source_name": source_name, "source_file": source_ref,
            "sha256": sha256, "effective_date": effective_date,
            "started_at": started, "rows_read": len(rows) + len(rejected),
        }).lastrowid

    inserted = updated = mapped = 0
    reject_details = rejected[:100]
    try:
        with engine.begin() as conn:
            # Keep every source row, including non-equity and malformed rows.
            # `source_row_number` is the corrected MySQL-safe column name.
            all_raw = [(r.row_number, r.raw) for r in rows]
            all_raw.extend((int(r["row_number"]), r["raw"]) for r in rejected)
            for row_number, raw in sorted(all_raw, key=lambda item: item[0]):
                normalized_raw = {_norm_header(k): v for k, v in raw.items()}
                key = "|".join((normalized_raw.get("ISIN", ""), normalized_raw.get("TCKRSYMB", normalized_raw.get("SYMBOL", "")), normalized_raw.get("SCTYSRS", normalized_raw.get("SERIES", ""))))[:128]
                conn.execute(text("""
                    INSERT INTO security_master_source_records
                        (import_run_id, source_row_number, source_key, raw_record)
                    VALUES (:run_id, :row_number, :source_key, :raw_record)
                """), {
                    "run_id": run_id, "row_number": row_number,
                    "source_key": key or None, "raw_record": json.dumps(raw, ensure_ascii=False),
                })

            for item in rows:
                security = conn.execute(text("""
                    SELECT security_id FROM securities WHERE primary_isin = :isin
                    ORDER BY security_id LIMIT 1
                """), {"isin": item.isin}).first()
                if security:
                    security_id = int(security[0])
                else:
                    security_id = int(conn.execute(text("""
                        INSERT INTO securities (security_type, security_name, primary_isin, issuer_name)
                        VALUES ('EQUITY', :name, :isin, :issuer)
                    """), {
                        "name": item.security_name,
                        "isin": item.isin,
                        "issuer": item.security_name,
                    }).lastrowid)

                current = conn.execute(text("""
                    SELECT listing_id, security_id, isin, symbol, series, valid_from
                    FROM security_listings
                    WHERE exchange_code = 'NSE' AND segment_code = 'CM'
                      AND symbol = :symbol AND series = :series AND valid_to IS NULL
                    ORDER BY listing_id DESC LIMIT 1
                """), {"symbol": item.symbol, "series": item.series}).first()

                if current and current.isin == item.isin:
                    conn.execute(text("""
                        UPDATE security_listings
                        SET security_id = :security_id, exchange_instrument_id = :instrument_id,
                            listing_date = COALESCE(:listing_date, listing_date),
                            listing_status = 'ACTIVE', market_board = :market_board,
                            source_name = :source_name, source_reference = :source_reference
                        WHERE listing_id = :listing_id
                    """), {
                        "security_id": security_id, "instrument_id": item.instrument_id,
                        "listing_date": item.listing_date, "market_board": market_board,
                        "source_name": source_name, "source_reference": source_ref,
                        "listing_id": current.listing_id,
                    })
                    updated += 1
                    continue

                # Same symbol/series with a different ISIN means a new identity,
                # not an update to the old security. Close the previous listing.
                if current and current.isin != item.isin:
                    close_date = effective_date - timedelta(days=1)
                    if current.valid_from > close_date:
                        raise ValueError(f"Conflicting same-day listing identity for {item.symbol}/{item.series}")
                    conn.execute(text("""
                        UPDATE security_listings
                        SET valid_to = :valid_to, delisting_date = :valid_to,
                            listing_status = 'REPLACED'
                        WHERE listing_id = :listing_id
                    """), {"valid_to": close_date, "listing_id": current.listing_id})

                # A single current snapshot can contain multiple active ticker
                # records for one ISIN. Do not infer a rename or close an older
                # listing without authoritative symbol-history evidence.
                previous_symbol = conn.execute(text("""
                    SELECT listing_id, symbol, valid_from
                    FROM security_listings
                    WHERE exchange_code = 'NSE' AND segment_code = 'CM'
                      AND isin = :isin AND series = :series AND valid_to IS NULL
                      AND symbol <> :symbol
                    ORDER BY listing_id DESC LIMIT 1
                """), {"isin": item.isin, "series": item.series, "symbol": item.symbol}).first()
                if previous_symbol:
                    # Retain both listing records pending authoritative history.
                    pass

                if item.listing_date is not None:
                    valid_from = item.listing_date
                elif map_existing_bars:
                    valid_from = _first_bar_date(conn, item.symbol, item.series, item.isin, effective_date)
                else:
                    # Avoid one SQL lookup per listing during fast snapshot import.
                    valid_from = effective_date
                listing_id = conn.execute(text("""
                    INSERT INTO security_listings
                        (security_id, exchange_code, segment_code, symbol, series, isin,
                         exchange_instrument_id, listing_date, valid_from, listing_status,
                         market_board, source_name, source_reference)
                    VALUES
                        (:security_id, 'NSE', 'CM', :symbol, :series, :isin,
                         :instrument_id, :listing_date, :valid_from, 'ACTIVE',
                         :market_board, :source_name, :source_reference)
                """), {
                    "security_id": security_id, "symbol": item.symbol, "series": item.series,
                    "isin": item.isin, "instrument_id": item.instrument_id,
                    "listing_date": item.listing_date, "valid_from": valid_from,
                    "market_board": market_board, "source_name": source_name,
                    "source_reference": source_ref,
                }).lastrowid
                inserted += 1

            if map_existing_bars:
                result = conn.execute(text("""
                    INSERT IGNORE INTO daily_ohlcv_listing_map
                        (trade_date, symbol, series, listing_id, mapping_method, mapping_confidence)
                    SELECT b.trade_date, b.symbol, b.series, l.listing_id,
                           CASE WHEN b.isin = l.isin THEN 'ISIN_SYMBOL_SERIES' ELSE 'SYMBOL_SERIES_NO_ISIN' END,
                           CASE WHEN b.isin = l.isin THEN 0.9800 ELSE 0.8000 END
                    FROM daily_ohlcv b
                    JOIN security_listings l
                      ON l.exchange_code = 'NSE' AND l.segment_code = 'CM'
                     AND l.symbol = b.symbol AND l.series = b.series
                     AND (b.isin = l.isin OR b.isin IS NULL)
                     AND b.trade_date >= l.valid_from
                     AND (l.valid_to IS NULL OR b.trade_date <= l.valid_to)
                    WHERE l.source_name = :source_name
                """), {"source_name": source_name})
                mapped = int(result.rowcount or 0)

            summary = {
                "rejected": reject_details,
                "rejected_count": len(rejected),
                "note": "Non-equity and malformed source rows are retained in security_master_source_records; only valid equity rows create listings.",
            }
            conn.execute(text("""
                UPDATE security_master_import_runs
                SET finished_at = :finished_at, status = 'COMPLETED',
                    rows_inserted = :inserted, rows_updated = :updated,
                    rows_rejected = :rejected, error_summary = :summary
                WHERE id = :run_id
            """), {
                "finished_at": datetime.now(timezone.utc).replace(tzinfo=None),
                "inserted": inserted, "updated": updated, "rejected": len(rejected),
                "summary": json.dumps(summary, ensure_ascii=False), "run_id": run_id,
            })
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE security_master_import_runs
                SET finished_at = :finished_at, status = 'FAILED', error_summary = :error
                WHERE id = :run_id
            """), {
                "finished_at": datetime.now(timezone.utc).replace(tzinfo=None),
                "error": str(exc)[:60000], "run_id": run_id,
            })
        raise

    return {
        "import_run_id": int(run_id), "source_format": source_format,
        "source_file": source_ref, "source_sha256": sha256,
        "rows_read": len(rows) + len(rejected), "valid_equity_rows": len(rows),
        "listings_inserted": inserted, "listings_updated": updated,
        "rows_rejected": len(rejected), "historical_bars_mapped": mapped,
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Import an NSE CM security-master CSV/GZIP into MySQL")
    parser.add_argument("--file", required=True, help="Path to NSE MII CM security file (.csv or .csv.gz), or NSE equity securities CSV")
    parser.add_argument("--effective-date", required=True, type=date.fromisoformat, help="Snapshot effective date YYYY-MM-DD")
    parser.add_argument("--market-board", choices=("MAINBOARD", "SME"), default="MAINBOARD")
    parser.add_argument("--no-map-bars", action="store_true", help="Do not map existing daily_ohlcv rows in this run")
    args = parser.parse_args()
    result = import_security_master(
        make_engine(), args.file, args.effective_date,
        market_board=args.market_board,
        map_existing_bars=not args.no_map_bars,
    )
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
