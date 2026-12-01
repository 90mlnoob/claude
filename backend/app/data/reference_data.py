"""Import normalized NSE reference-data events into isolated SQL tables.

The importer accepts CSV/CSV.GZ files with the canonical headers documented in
`docs/reference-data-imports.md`. Source-specific NSE layouts are deliberately
normalized before persistence; raw source rows are always retained for audit.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text

from app.data.bhavcopy import make_engine

ALIASES: dict[str, tuple[str, ...]] = {
    "symbol": ("SYMBOL", "TCKRSYMB", "TRADINGSYMBOL", "OLD_SYMBOL", "OLD_TICKER"),
    "old_symbol": ("OLD_SYMBOL", "OLD_TICKER", "OLDSYMBOL", "OLDTRADINGSYMBOL"),
    "new_symbol": ("NEW_SYMBOL", "NEW_TICKER", "NEWSYMBOL", "NEWTRADINGSYMBOL"),
    "series": ("SERIES", "SCTYSRS", "SECURITY_SERIES"),
    "isin": ("ISIN", "ISIN_CODE", "ISINNUMBER"),
    "action_type": ("ACTION_TYPE", "PURPOSE", "CORPORATE_ACTION", "ACTION"),
    "announcement_date": ("ANNOUNCEMENT_DATE", "BROADCAST_DATE", "ANNOUNCED_ON"),
    "ex_date": ("EX_DATE", "EXDATE"),
    "record_date": ("RECORD_DATE", "RECORDDATE"),
    "effective_date": ("EFFECTIVE_DATE", "EFFECTIVE_FROM", "FROM_DATE"),
    "ratio_numerator": ("RATIO_NUMERATOR", "NEW_SHARES", "BONUS_SHARES", "NUMERATOR"),
    "ratio_denominator": ("RATIO_DENOMINATOR", "OLD_SHARES", "EXISTING_SHARES", "DENOMINATOR"),
    "cash_amount": ("CASH_AMOUNT", "DIVIDEND_AMOUNT", "AMOUNT_PER_SHARE", "AMOUNT"),
    "source_action_id": ("SOURCE_ACTION_ID", "ACTION_ID", "CIRCULAR_NUMBER", "REFERENCE_NO"),
    "status_code": ("STATUS_CODE", "STATUS", "TRADING_STATUS"),
    "framework": ("FRAMEWORK", "SURVEILLANCE_FRAMEWORK", "MEASURE"),
    "stage": ("STAGE", "SURVEILLANCE_STAGE", "GSM_STAGE", "ASM_STAGE"),
    "effective_from": ("EFFECTIVE_FROM", "EFFECTIVE_DATE", "FROM_DATE"),
    "effective_to": ("EFFECTIVE_TO", "END_DATE", "TO_DATE"),
    "trading_frequency": ("TRADING_FREQUENCY", "FREQUENCY", "TRADING_PERIODICITY"),
    "allowed_weekday": ("ALLOWED_WEEKDAY", "TRADING_DAY", "WEEKDAY"),
    "reason": ("REASON", "REMARKS", "NOTES", "DESCRIPTION"),
    "session_date": ("SESSION_DATE", "TRADE_DATE", "DATE", "HOLIDAY_DATE"),
    "session_status": ("SESSION_STATUS", "STATUS", "MARKET_STATUS"),
    "session_type": ("SESSION_TYPE", "TYPE", "MARKET_TYPE"),
    "market_open": ("MARKET_OPEN", "OPEN_TIME"),
    "market_close": ("MARKET_CLOSE", "CLOSE_TIME"),
}

KIND_SOURCE = {
    "corporate-actions": "NSE_CORPORATE_ACTIONS",
    "surveillance": "NSE_SURVEILLANCE",
    "symbol-changes": "NSE_SYMBOL_CHANGES",
    "calendar": "NSE_TRADING_CALENDAR",
}


def _header(value: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", value.strip().upper())


def _parse_date(value: str | None) -> date | None:
    if not value or not value.strip():
        return None
    raw = value.strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y%m%d", "%d-%b-%y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Unrecognized date value: {raw!r}")


def _decimal(value: str | None) -> Decimal | None:
    if value is None or not value.strip():
        return None
    try:
        return Decimal(value.replace(",", "").replace("₹", "").strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value: {value!r}") from exc


def _weekday(value: str | None) -> int | None:
    if not value or not value.strip():
        return None
    raw = value.strip().upper()
    if raw.isdigit():
        number = int(raw)
        if 1 <= number <= 7:
            return number
    names = {"MONDAY": 1, "TUESDAY": 2, "WEDNESDAY": 3, "THURSDAY": 4,
             "FRIDAY": 5, "SATURDAY": 6, "SUNDAY": 7,
             "MON": 1, "TUE": 2, "WED": 3, "THU": 4, "FRI": 5, "SAT": 6, "SUN": 7}
    if raw in names:
        return names[raw]
    raise ValueError(f"Unrecognized weekday: {value!r}")


def _read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def _read_csv(path: Path) -> tuple[str, str, list[dict[str, str]]]:
    payload = _read_bytes(path)
    digest = hashlib.sha256(payload).hexdigest()
    if path.suffix.lower() == ".gz":
        content = gzip.decompress(payload).decode("utf-8-sig")
    elif path.suffix.lower() == ".zip":
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise ValueError("ZIP must contain exactly one CSV file")
            content = archive.read(names[0]).decode("utf-8-sig")
    else:
        try:
            content = payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = payload.decode("cp1252")
    try:
        dialect = csv.Sniffer().sniff(content[:8192], delimiters=",;|\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(content), dialect=dialect)
    if not reader.fieldnames:
        raise ValueError("Reference-data CSV has no header")
    rows = [{str(k).strip(): (v or "").strip() for k, v in row.items() if k}
            for row in reader]
    return digest, content, rows


def _normalize(raw: dict[str, str]) -> dict[str, str]:
    lookup = {_header(k): v for k, v in raw.items()}
    result: dict[str, str] = {}
    for field, aliases in ALIASES.items():
        result[field] = next((lookup[a] for alias in aliases if (a := _header(alias)) in lookup and lookup[a]), "")
    return result


def parse_reference_csv(path: str | Path, kind: str) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse a normalized reference-data file; preserve unrecognized rows as rejects."""
    if kind not in KIND_SOURCE:
        raise ValueError(f"Unsupported reference-data kind: {kind}")
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(file_path)
    digest, _content, raw_rows = _read_csv(file_path)
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for row_number, raw in enumerate(raw_rows, start=2):
        row = _normalize(raw)
        try:
            if kind == "corporate-actions":
                if not row["isin"] and not row["symbol"]:
                    raise ValueError("Corporate action needs ISIN or symbol")
                if not row["action_type"]:
                    raise ValueError("Missing action_type")
                event_date = _parse_date(row["ex_date"]) or _parse_date(row["effective_date"])
                if event_date is None:
                    raise ValueError("Corporate action needs ex_date or effective_date")
                numerator, denominator = _decimal(row["ratio_numerator"]), _decimal(row["ratio_denominator"])
                if (numerator is None) != (denominator is None):
                    raise ValueError("Both ratio numerator and denominator are required")
                if numerator is not None and (numerator <= 0 or denominator <= 0):
                    raise ValueError("Corporate-action ratio must be positive")
                accepted.append({**row, "row_number": row_number, "raw": raw,
                    "announcement_date": _parse_date(row["announcement_date"]),
                    "ex_date": _parse_date(row["ex_date"]),
                    "record_date": _parse_date(row["record_date"]),
                    "effective_date": _parse_date(row["effective_date"]),
                    "ratio_numerator": numerator, "ratio_denominator": denominator,
                    "cash_amount": _decimal(row["cash_amount"])})
            elif kind == "surveillance":
                if not row["symbol"] and not row["isin"]:
                    raise ValueError("Surveillance row needs ISIN or symbol")
                start = _parse_date(row["effective_from"])
                if start is None:
                    raise ValueError("Surveillance row needs effective_from")
                end = _parse_date(row["effective_to"])
                if end and end < start:
                    raise ValueError("effective_to is before effective_from")
                accepted.append({**row, "row_number": row_number, "raw": raw,
                    "effective_from": start, "effective_to": end,
                    "allowed_weekday_iso": _weekday(row["allowed_weekday"])})
            elif kind == "symbol-changes":
                if not row["old_symbol"] or not row["new_symbol"]:
                    raise ValueError("Symbol change needs old_symbol and new_symbol")
                if not row["isin"]:
                    raise ValueError("Symbol change needs ISIN to avoid ticker-only identity guesses")
                effective = _parse_date(row["effective_date"])
                if effective is None:
                    raise ValueError("Symbol change needs effective_date")
                accepted.append({**row, "row_number": row_number, "raw": raw,
                                 "effective_date": effective})
            else:
                session = _parse_date(row["session_date"])
                if session is None:
                    raise ValueError("Calendar row needs session_date")
                status = row["session_status"].upper()
                if status not in {"OPEN", "CLOSED", "SPECIAL"}:
                    raise ValueError("session_status must be OPEN, CLOSED or SPECIAL")
                accepted.append({**row, "row_number": row_number, "raw": raw,
                                 "session_date": session, "session_status": status})
        except (ValueError, InvalidOperation) as exc:
            rejected.append({"row_number": row_number, "reason": str(exc), "raw": raw})
    if not accepted and raw_rows:
        raise ValueError(f"No valid rows in {kind} file; rejected={len(rejected)}")
    return digest, accepted, rejected


def _resolve_listing(conn, row: dict[str, Any], event_date: date):
    isin = (row.get("isin") or "").upper().strip()
    symbol = (row.get("symbol") or "").upper().strip()
    series = (row.get("series") or "").upper().strip()
    if isin:
        matches = conn.execute(text("""
            SELECT listing_id, security_id, symbol, series, isin
            FROM security_listings
            WHERE exchange_code='NSE' AND segment_code='CM' AND isin=:isin
              AND (:symbol='' OR symbol=:symbol)
              AND (:series='' OR series=:series)
              AND valid_from <= :event_date AND (valid_to IS NULL OR valid_to >= :event_date)
            ORDER BY listing_id
        """), {"isin": isin, "symbol": symbol, "series": series, "event_date": event_date}).all()
    else:
        matches = conn.execute(text("""
            SELECT listing_id, security_id, symbol, series, isin
            FROM security_listings
            WHERE exchange_code='NSE' AND segment_code='CM'
              AND symbol=:symbol AND (:series='' OR series=:series)
              AND valid_from <= :event_date AND (valid_to IS NULL OR valid_to >= :event_date)
            ORDER BY listing_id
        """), {"symbol": symbol, "series": series, "event_date": event_date}).all()
    if len(matches) != 1:
        raise ValueError(f"Listing resolution {'not found' if not matches else 'ambiguous'} for {symbol or isin}/{series} on {event_date}")
    return matches[0]


def import_reference_data(engine: Engine, file_path: str | Path, kind: str,
                          effective_date: date | None = None) -> dict[str, Any]:
    """Import corporate actions, surveillance, symbol changes or calendar rows.

    This command is intentionally offline: it imports an operator-downloaded
    exchange report and never calls an NSE endpoint itself.
    """
    path = Path(file_path)
    digest, accepted, rejected = parse_reference_csv(path, kind)
    source_name = KIND_SOURCE[kind]
    snapshot_date = effective_date or date.today()
    with engine.begin() as conn:
        prior = conn.execute(text("""
            SELECT import_run_id, status FROM reference_data_import_runs
            WHERE source_kind=:kind AND source_sha256=:sha
            ORDER BY import_run_id DESC LIMIT 1
        """), {"kind": kind, "sha": digest}).first()
        started_at = datetime.now(timezone.utc).replace(tzinfo=None)
        if prior and prior.status == "COMPLETED":
            return {"status": "SKIPPED_ALREADY_IMPORTED", "import_run_id": int(prior.import_run_id),
                    "source_sha256": digest, "rows_imported": 0}
        if prior:
            run_id = int(prior.import_run_id)
            conn.execute(text("""UPDATE reference_data_import_runs
                SET source_file=:file,effective_date=:effective,started_at=:started,
                    finished_at=NULL,status='RUNNING',rows_read=:read,rows_imported=0,
                    rows_rejected=0,error_summary=NULL WHERE import_run_id=:run"""),
                {"file": path.name, "effective": snapshot_date, "started": started_at,
                 "read": len(accepted) + len(rejected), "run": run_id})
        else:
            run_id = conn.execute(text("""
                INSERT INTO reference_data_import_runs
                    (source_kind, source_name, source_file, source_sha256, effective_date,
                     started_at, status, rows_read)
                VALUES (:kind, :source, :file, :sha, :effective, :started, 'RUNNING', :read)
            """), {"kind": kind, "source": source_name, "file": path.name, "sha": digest,
                  "effective": snapshot_date, "started": started_at,
                  "read": len(accepted) + len(rejected)}).lastrowid

    imported = 0
    try:
        with engine.begin() as conn:
            all_rows = [(r["row_number"], r["raw"], "ACCEPTED", None) for r in accepted]
            all_rows += [(r["row_number"], r["raw"], "REJECTED", r["reason"]) for r in rejected]
            for row_no, raw, outcome, reason in sorted(all_rows):
                conn.execute(text("""
                    INSERT INTO reference_data_source_records
                        (import_run_id, source_row_number, row_outcome, rejection_reason, raw_record)
                    VALUES (:run, :row, :outcome, :reason, :raw)
                """), {"run": run_id, "row": row_no, "outcome": outcome,
                      "reason": reason, "raw": json.dumps(raw, ensure_ascii=False)})

            sort_key = {
                "corporate-actions": lambda r: r.get("ex_date") or r.get("effective_date") or date.min,
                "surveillance": lambda r: r.get("effective_from") or date.min,
                "symbol-changes": lambda r: r.get("effective_date") or date.min,
                "calendar": lambda r: r.get("session_date") or date.min,
            }[kind]
            for row in sorted(accepted, key=sort_key):
                if kind == "calendar":
                    conn.execute(text("""
                        INSERT INTO trading_calendar
                            (exchange_code, session_date, session_status, session_type,
                             market_open, market_close, source_name, source_reference)
                        VALUES ('NSE', :day, :status, :type, :open, :close, :source, :ref)
                        ON DUPLICATE KEY UPDATE session_status=VALUES(session_status),
                            session_type=VALUES(session_type), market_open=VALUES(market_open),
                            market_close=VALUES(market_close), source_name=VALUES(source_name),
                            source_reference=VALUES(source_reference)
                    """), {"day": row["session_date"], "status": row["session_status"],
                          "type": row.get("session_type") or "REGULAR", "open": row.get("market_open") or None,
                          "close": row.get("market_close") or None, "source": source_name, "ref": path.name})
                elif kind == "corporate-actions":
                    event_date = row.get("ex_date") or row.get("effective_date")
                    listing = _resolve_listing(conn, row, event_date)
                    action_type = re.sub(r"[^A-Z0-9_]", "_", row["action_type"].upper()).strip("_")[:32]
                    action_id = (
                        f"{listing.security_id}:{row['source_action_id']}"[:128]
                        if row.get("source_action_id") else hashlib.sha256(
                            f"{listing.security_id}|{action_type}|{event_date}|{row.get('record_date')}|{row.get('cash_amount')}|{row.get('ratio_numerator')}|{row.get('ratio_denominator')}".encode()
                        ).hexdigest()[:64]
                    )
                    exists = conn.execute(text("""SELECT corporate_action_id FROM corporate_actions
                        WHERE source_name=:source AND source_action_id=:action_id"""),
                        {"source": source_name, "action_id": action_id}).first()
                    if not exists:
                        conn.execute(text("""
                            INSERT INTO corporate_actions
                                (security_id, listing_id, action_type, announcement_date, ex_date,
                                 record_date, effective_date, ratio_numerator, ratio_denominator,
                                 cash_amount, action_status, adjustment_policy, source_name,
                                 source_action_id, source_reference, source_payload)
                            VALUES (:security, :listing, :type, :announcement, :ex_date,
                                :record_date, :effective, :num, :den, :cash, 'CONFIRMED',
                                'REVIEW_REQUIRED', :source, :action_id, :ref, :payload)
                        """), {"security": listing.security_id, "listing": listing.listing_id,
                              "type": action_type, "announcement": row.get("announcement_date"),
                              "ex_date": row.get("ex_date"), "record_date": row.get("record_date"),
                              "effective": row.get("effective_date"), "num": row.get("ratio_numerator"),
                              "den": row.get("ratio_denominator"), "cash": row.get("cash_amount"),
                              "source": source_name, "action_id": action_id, "ref": path.name,
                              "payload": json.dumps(row["raw"], ensure_ascii=False)})
                elif kind == "surveillance":
                    event_date = row["effective_from"]
                    listing = _resolve_listing(conn, row, event_date)
                    framework = (row.get("framework") or "OTHER").upper()[:24]
                    stage = (row.get("stage") or "").upper()[:24] or None
                    status = (row.get("status_code") or "RESTRICTED").upper()[:32]
                    payload = json.dumps(row["raw"], ensure_ascii=False)
                    next_status = conn.execute(text("""SELECT MIN(effective_from)
                        FROM security_status_history WHERE listing_id=:listing
                          AND surveillance_framework=:framework AND effective_from>:start"""),
                        {"listing": listing.listing_id, "framework": framework, "start": event_date}).scalar_one_or_none()
                    status_end = row.get("effective_to") or (next_status - timedelta(days=1) if next_status else None)
                    duplicate = conn.execute(text("""SELECT status_history_id FROM security_status_history
                        WHERE listing_id=:listing AND status_code=:status AND effective_from=:start
                          AND ((effective_to IS NULL AND :end IS NULL) OR effective_to=:end)
                          AND COALESCE(surveillance_framework,'')=:framework
                          AND COALESCE(surveillance_stage,'')=COALESCE(:stage,'') LIMIT 1"""),
                        {"listing": listing.listing_id, "status": status, "start": event_date,
                         "end": status_end, "framework": framework, "stage": stage}).first()
                    if not duplicate:
                        conn.execute(text("""UPDATE security_status_history SET effective_to=:prior_end
                            WHERE listing_id=:listing AND surveillance_framework=:framework
                              AND effective_from<:start
                              AND (effective_to IS NULL OR effective_to>=:start)"""),
                            {"prior_end": event_date - timedelta(days=1),
                             "listing": listing.listing_id, "framework": framework, "start": event_date})
                        conn.execute(text("""INSERT INTO security_status_history
                            (listing_id,status_code,surveillance_framework,surveillance_stage,
                             effective_from,effective_to,reason,source_name,source_reference,source_payload)
                            VALUES (:listing,:status,:framework,:stage,:start,:end,:reason,:source,:ref,:payload)"""),
                            {"listing": listing.listing_id, "status": status, "framework": framework,
                             "stage": stage, "start": event_date, "end": status_end,
                             "reason": row.get("reason") or None, "source": source_name,
                             "ref": path.name, "payload": payload})
                    restriction_type = framework if framework in {"GSM", "ASM", "ESM", "TRADE_TO_TRADE", "PCA"} else "SURVEILLANCE"
                    frequency = (row.get("trading_frequency") or "").upper() or None
                    weekday = row.get("allowed_weekday_iso")
                    next_restriction = conn.execute(text("""SELECT MIN(effective_from)
                        FROM security_trading_restrictions WHERE listing_id=:listing
                          AND restriction_type=:type AND effective_from>:start"""),
                        {"listing": listing.listing_id, "type": restriction_type, "start": event_date}).scalar_one_or_none()
                    restriction_end = row.get("effective_to") or (next_restriction - timedelta(days=1) if next_restriction else None)
                    restriction = conn.execute(text("""SELECT restriction_id FROM security_trading_restrictions
                        WHERE listing_id=:listing AND restriction_type=:type AND effective_from=:start
                          AND ((effective_to IS NULL AND :end IS NULL) OR effective_to=:end)
                          AND COALESCE(stage,'')=COALESCE(:stage,'') LIMIT 1"""),
                        {"listing": listing.listing_id, "type": restriction_type,
                         "start": event_date, "end": restriction_end, "stage": stage}).first()
                    if not restriction:
                        conn.execute(text("""UPDATE security_trading_restrictions SET effective_to=:prior_end
                            WHERE listing_id=:listing AND restriction_type=:type
                              AND effective_from<:start
                              AND (effective_to IS NULL OR effective_to>=:start)"""),
                            {"prior_end": event_date - timedelta(days=1), "listing": listing.listing_id,
                             "type": restriction_type, "start": event_date})
                        conn.execute(text("""INSERT INTO security_trading_restrictions
                            (listing_id,restriction_type,framework,stage,effective_from,effective_to,
                             trading_frequency,allowed_weekday_iso,notes,source_name,source_reference,source_payload)
                            VALUES (:listing,:type,:framework,:stage,:start,:end,:frequency,:weekday,
                             :notes,:source,:ref,:payload)"""),
                            {"listing": listing.listing_id, "type": restriction_type,
                             "framework": framework, "stage": stage, "start": event_date,
                             "end": restriction_end, "frequency": frequency,
                             "weekday": weekday, "notes": row.get("reason") or None,
                             "source": source_name, "ref": path.name, "payload": payload})
                else:  # symbol-changes
                    # Resolve the permanent security by ISIN first. A current
                    # snapshot may contain only the new ticker, so do not require
                    # the old ticker to exist in the current security master.
                    identity = conn.execute(text("""SELECT security_id, market_board
                        FROM security_listings WHERE exchange_code='NSE' AND segment_code='CM'
                          AND isin=:isin AND series=:series
                        ORDER BY valid_from DESC LIMIT 1"""),
                        {"isin": row["isin"], "series": row.get("series") or "EQ"}).first()
                    if not identity:
                        raise ValueError(f"No security-master identity for ISIN {row['isin']}; import the NSE security master first")
                    close_date = row["effective_date"] - timedelta(days=1)
                    old_listing = conn.execute(text("""SELECT listing_id, valid_from FROM security_listings
                        WHERE exchange_code='NSE' AND segment_code='CM' AND symbol=:old
                          AND series=:series AND isin=:isin
                        ORDER BY valid_from DESC LIMIT 1"""),
                        {"old": row["old_symbol"], "series": row.get("series") or "EQ",
                         "isin": row["isin"]}).first()
                    if old_listing:
                        old_listing_id = int(old_listing.listing_id)
                        if old_listing.valid_from > close_date:
                            raise ValueError(f"Old ticker {row['old_symbol']} starts after its reported change date")
                        conn.execute(text("""UPDATE security_listings
                            SET valid_to=:close_date, listing_status='RENAMED'
                            WHERE listing_id=:listing_id"""),
                            {"close_date": close_date, "listing_id": old_listing_id})
                    else:
                        first_old_bar = conn.execute(text("""SELECT MIN(trade_date)
                            FROM daily_ohlcv WHERE symbol=:old AND series=:series
                              AND (isin=:isin OR isin IS NULL OR isin='')
                              AND trade_date<=:close_date"""),
                            {"old": row["old_symbol"], "series": row.get("series") or "EQ",
                             "isin": row["isin"], "close_date": close_date}).scalar_one_or_none()
                        old_valid_from = first_old_bar or close_date
                        old_listing_id = conn.execute(text("""INSERT INTO security_listings
                            (security_id,exchange_code,segment_code,symbol,series,isin,
                             valid_from,valid_to,listing_status,market_board,source_name,source_reference)
                            VALUES (:security,'NSE','CM',:symbol,:series,:isin,:valid_from,
                             :valid_to,'RENAMED',:board,:source,:ref)"""),
                            {"security": identity.security_id, "symbol": row["old_symbol"],
                             "series": row.get("series") or "EQ", "isin": row["isin"],
                             "valid_from": old_valid_from, "valid_to": close_date,
                             "board": identity.market_board, "source": source_name,
                             "ref": path.name}).lastrowid
                    new_listing = conn.execute(text("""SELECT listing_id FROM security_listings
                        WHERE exchange_code='NSE' AND segment_code='CM' AND symbol=:new
                          AND series=:series AND isin=:isin AND valid_to IS NULL
                        ORDER BY valid_from DESC LIMIT 1"""),
                        {"new": row["new_symbol"], "series": row.get("series") or "EQ",
                         "isin": row["isin"]}).first()
                    if new_listing:
                        conn.execute(text("""UPDATE security_listings SET valid_from=:effective
                            WHERE listing_id=:listing_id"""),
                            {"effective": row["effective_date"], "listing_id": new_listing.listing_id})
                    exists = conn.execute(text("""SELECT symbol_history_id FROM security_symbol_history
                        WHERE listing_id=:listing AND old_symbol=:old AND new_symbol=:new AND effective_date=:effective"""),
                        {"listing": old_listing_id, "old": row["old_symbol"],
                         "new": row["new_symbol"], "effective": row["effective_date"]}).first()
                    if not exists:
                        conn.execute(text("""INSERT INTO security_symbol_history
                            (listing_id,old_symbol,new_symbol,effective_date,reason,source_name,source_reference,source_payload)
                            VALUES (:listing,:old,:new,:effective,:reason,:source,:ref,:payload)"""),
                            {"listing": old_listing_id, "old": row["old_symbol"],
                             "new": row["new_symbol"], "effective": row["effective_date"],
                             "reason": row.get("reason") or "Exchange-published symbol change",
                             "source": source_name, "ref": path.name,
                             "payload": json.dumps(row["raw"], ensure_ascii=False)})
                imported += 1

            conn.execute(text("""UPDATE reference_data_import_runs
                SET finished_at=:finished,status='COMPLETED',rows_imported=:imported,
                    rows_rejected=:rejected,error_summary=:summary WHERE import_run_id=:run"""),
                {"finished": datetime.now(timezone.utc).replace(tzinfo=None),
                 "imported": imported, "rejected": len(rejected),
                 "summary": json.dumps(rejected[:100], ensure_ascii=False), "run": run_id})
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(text("""UPDATE reference_data_import_runs SET finished_at=:finished,
                status='FAILED',error_summary=:error WHERE import_run_id=:run"""),
                {"finished": datetime.now(timezone.utc).replace(tzinfo=None),
                 "error": str(exc)[:60000], "run": run_id})
        raise
    return {"status": "COMPLETED", "import_run_id": int(run_id), "kind": kind,
            "source_file": path.name, "source_sha256": digest,
            "rows_read": len(accepted) + len(rejected), "rows_imported": imported,
            "rows_rejected": len(rejected), "rejected_preview": rejected[:20]}


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Import NSE reference data into isolated MySQL tables")
    parser.add_argument("--kind", required=True, choices=tuple(KIND_SOURCE))
    parser.add_argument("--file", required=True)
    parser.add_argument("--effective-date", type=date.fromisoformat)
    args = parser.parse_args()
    result = import_reference_data(make_engine(), args.file, args.kind, args.effective_date)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
