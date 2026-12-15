"""Sync NSE index constituents into the durable NSE universe reference tables.

Uses the public nselib indices adapter. Current constituent snapshots are
append-only by snapshot date; older snapshots are never overwritten.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy import BigInteger, Column, Date, DateTime, Integer, JSON, MetaData, String, Table, Text, insert, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.data.bhavcopy import make_engine

metadata = MetaData()
index_catalog = Table(
    "nse_universe_indices", metadata,
    Column("index_code", String(80), primary_key=True),
    Column("index_name", String(160), nullable=False),
    Column("index_category", String(40), nullable=False),
    Column("source_name", String(80), nullable=False),
    Column("is_active", Integer, nullable=False, default=1),
    Column("last_seen_snapshot_date", Date),
    Column("updated_at", DateTime, nullable=False),
)
index_memberships = Table(
    "nse_universe_index_memberships", metadata,
    Column("snapshot_date", Date, primary_key=True),
    Column("index_code", String(80), primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("series", String(8), primary_key=True),
    Column("company_name", String(255)),
    Column("industry", String(160)),
    Column("isin", String(16)),
    Column("sector_name", String(160)),
    Column("source_name", String(80), nullable=False),
    Column("raw_payload", JSON),
    Column("recorded_at", DateTime, nullable=False),
)
universe_symbols = Table(
    "nse_universe_symbols", metadata,
    Column("snapshot_date", Date, primary_key=True),
    Column("symbol", String(32), primary_key=True),
    Column("series", String(8), primary_key=True),
    Column("company_name", String(255)),
    Column("isin", String(16)),
    Column("listing_date", Date),
    Column("face_value", String(32)),
    Column("paid_up_value", String(32)),
    Column("market_lot", String(32)),
    Column("source_name", String(80), nullable=False),
    Column("raw_payload", JSON),
    Column("recorded_at", DateTime, nullable=False),
)
sync_runs = Table(
    "nse_universe_sync_runs", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("snapshot_date", Date, nullable=False),
    Column("started_at", DateTime, nullable=False),
    Column("finished_at", DateTime),
    Column("status", String(24), nullable=False),
    Column("categories_json", JSON, nullable=False),
    Column("indices_attempted", Integer, nullable=False, default=0),
    Column("indices_loaded", Integer, nullable=False, default=0),
    Column("memberships_loaded", Integer, nullable=False, default=0),
    Column("universe_symbols_loaded", Integer, nullable=False, default=0),
    Column("error_summary", Text),
)

ALIASES = {
    "symbol": ("symbol", "nse symbol", "trading symbol", "ticker"),
    "series": ("series", "security series"),
    "company_name": ("company name", "company", "name of company", "security name"),
    "industry": ("industry", "basic industry", "industry name"),
    "isin": ("isin code", "isin", "isin number"),
}


def _key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().lower()).strip()


def _index_code(name: str, category: str) -> str:
    """Return the canonical code shared with the index OHLCV importer.

    The category remains metadata in nse_universe_indices; it must not be
    embedded in the key used by market_indices/index_ohlcv. For example,
    both the Nifty Bank membership snapshot and its history use NIFTY_BANK.
    """
    slug = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")
    code = slug if slug.startswith("NIFTY") else f"NIFTY_{slug}"
    # Index identifiers are stored in VARCHAR(64) across market_indices/index_ohlcv.
    if len(code) > 64:
        raise ValueError(f"Canonical NSE index code exceeds 64 characters: {code}")
    return code


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except Exception:
            pass
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _records(frame: Any) -> list[dict[str, Any]]:
    if frame is None:
        return []
    if hasattr(frame, "to_dict"):
        try:
            return [dict(x) for x in frame.to_dict(orient="records")]
        except TypeError:
            pass
    if isinstance(frame, list):
        return [dict(x) for x in frame if isinstance(x, dict)]
    if isinstance(frame, dict):
        return [dict(frame)]
    raise TypeError(f"Unsupported nselib constituent result: {type(frame).__name__}")


def normalize_constituents(frame: Any, *, index_name: str, category: str,
                            snapshot_date: date) -> list[dict[str, Any]]:
    rows = _records(frame)
    output: list[dict[str, Any]] = []
    for raw in rows:
        normalized = {_key(k): v for k, v in raw.items()}
        values: dict[str, Any] = {}
        for field, aliases in ALIASES.items():
            values[field] = next((normalized[a] for a in aliases if normalized.get(a) not in (None, "")), None)
        symbol = str(values["symbol"] or "").strip().upper()
        if not symbol or symbol in {"NAN", "NONE", "-"}:
            continue
        series = str(values["series"] or "EQ").strip().upper()
        if series != "EQ":
            continue
        isin = str(values["isin"] or "").strip().upper() or None
        if isin and (len(isin) != 12 or isin in {"NAN", "NONE"}):
            isin = None
        sector_name = index_name if category == "SectoralIndices" else None
        output.append({
            "snapshot_date": snapshot_date,
            "index_code": _index_code(index_name, category),
            "index_category": category,
            "index_name": index_name,
            "symbol": symbol,
            "series": series,
            "company_name": str(values["company_name"]).strip() if values["company_name"] else None,
            "industry": str(values["industry"]).strip() if values["industry"] else None,
            "isin": isin,
            "sector_name": sector_name,
            "source_name": "NSELIB_NSE_INDEX_CONSTITUENTS",
            "raw_payload": {str(k): _json_safe(v) for k, v in raw.items()},
            "recorded_at": datetime.now(timezone.utc).replace(tzinfo=None),
        })
    # De-duplicate malformed duplicate rows without losing deterministic output.
    unique: dict[tuple[str, str], dict[str, Any]] = {}
    for row in output:
        unique[(row["symbol"], row["series"])] = row
    return list(unique.values())


def fetch_nselib_constituents(categories: Iterable[str], *, snapshot_date: date | None = None) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Fetch current members using documented nselib indices APIs."""
    try:
        from nselib import indices  # type: ignore
    except ImportError as exc:
        raise RuntimeError("nselib is not installed. Run: pip install 'nselib>=2.5.1,<3'") from exc
    today = snapshot_date or date.today()
    all_rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for category in categories:
        try:
            names = indices.index_list(index_category=category)
        except Exception as exc:  # network/API changes must not abort other categories
            errors.append({"category": category, "index": "*", "error": str(exc)[:500]})
            continue
        for name in names:
            try:
                # Some listed indices (notably India VIX) have no constituent
                # CSV in nselib's configuration. They are valid indices, but
                # are not constituent universes and must not be requested.
                index_data = getattr(indices, "index_data", None)
                if index_data is not None:
                    config = index_data.get_class(category)
                    constituent_url = config.index_constituent_list_urls.get(name)
                    if not constituent_url:
                        continue

                # NSE can occasionally serve a transient/inconsistent CSV.
                # Retry pandas parser failures; never skip malformed rows or
                # silently accept a partial constituent file.
                import pandas as pd

                frame = None
                for attempt in range(3):
                    try:
                        frame = indices.constituent_stock_list(
                            index_category=category, index_name=name
                        )
                        break
                    except pd.errors.ParserError:
                        if attempt == 2:
                            raise
                        time.sleep(0.5 * (attempt + 1))

                rows = normalize_constituents(
                    frame, index_name=str(name), category=category, snapshot_date=today
                )
                if not rows:
                    errors.append({"category": category, "index": str(name), "error": "No EQ constituent rows returned"})
                    continue
                all_rows.extend(rows)
            except Exception as exc:
                errors.append({"category": category, "index": str(name), "error": str(exc)[:500]})
    return all_rows, errors


def _upsert(conn, table: Table, rows: list[dict[str, Any]], keys: tuple[str, ...]) -> None:
    if not rows:
        return
    if conn.dialect.name == "mysql":
        stmt = mysql_insert(table).values(rows)
        updates = {c.name: getattr(stmt.inserted, c.name) for c in table.columns if c.name not in keys}
        conn.execute(stmt.on_duplicate_key_update(**updates))
    elif conn.dialect.name == "sqlite":
        stmt = sqlite_insert(table).values(rows)
        updates = {c.name: getattr(stmt.excluded, c.name) for c in table.columns if c.name not in keys}
        conn.execute(stmt.on_conflict_do_update(index_elements=list(keys), set_=updates))
    else:
        for row in rows:
            conn.execute(insert(table).values(**row))


def persist_snapshot(engine, rows: list[dict[str, Any]], *, categories: list[str],
                     errors: list[dict[str, str]], snapshot_date: date | None = None,
                     symbols: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    snapshot_date = snapshot_date or date.today()
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    index_meta: dict[str, dict[str, Any]] = {}
    for row in rows:
        index_meta[row["index_code"]] = {
            "index_code": row["index_code"],
            "index_name": row.get("index_name") or row["sector_name"] or row["index_code"],
            "index_category": row.get("index_category") or ("SectoralIndices" if row.get("sector_name") else "UNKNOWN"),
            "source_name": row["source_name"], "is_active": 1,
            "last_seen_snapshot_date": snapshot_date, "updated_at": started,
        }
    loaded_indices = len(index_meta)
    symbols = symbols or []
    # Commit the run header separately so a failed data transaction remains auditable.
    with engine.begin() as conn:
        run_id = conn.execute(insert(sync_runs).values(
            snapshot_date=snapshot_date, started_at=started, status="RUNNING",
            categories_json=categories, indices_attempted=loaded_indices + len(errors),
            indices_loaded=0, memberships_loaded=0, universe_symbols_loaded=0,
        )).inserted_primary_key[0]
    try:
        with engine.begin() as conn:
            _upsert(conn, index_catalog, list(index_meta.values()), ("index_code",))
            membership_rows = [
                {key: value for key, value in row.items() if key not in {"index_category", "index_name"}}
                for row in rows
            ]
            _upsert(conn, index_memberships, membership_rows,
                    ("snapshot_date", "index_code", "symbol", "series"))
            _upsert(conn, universe_symbols, symbols, ("snapshot_date", "symbol", "series"))
            conn.execute(sync_runs.update().where(sync_runs.c.id == run_id).values(
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
                status="PARTIAL" if errors else "SUCCEEDED", indices_loaded=loaded_indices,
                memberships_loaded=len(rows), universe_symbols_loaded=len(symbols),
                error_summary=json.dumps(errors, ensure_ascii=False)[:12000] if errors else None,
            ))
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(sync_runs.update().where(sync_runs.c.id == run_id).values(
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None), status="FAILED",
                error_summary=str(exc)[:12000],
            ))
        raise
    return {"snapshot_date": snapshot_date.isoformat(), "indices_loaded": loaded_indices,
            "memberships_loaded": len(rows), "universe_symbols_loaded": len(symbols),
            "errors": errors, "status": "PARTIAL" if errors else "SUCCEEDED"}


def sync_nse_universe(*, categories: list[str] | None = None, engine=None,
                      snapshot_date: date | None = None) -> dict[str, Any]:
    categories = categories or ["SectoralIndices", "BroadMarketIndices"]
    snapshot_date = snapshot_date or date.today()
    rows, errors = fetch_nselib_constituents(categories, snapshot_date=snapshot_date)
    symbols: list[dict[str, Any]] = []
    try:
        from nselib import capital_market  # type: ignore
        frame = capital_market.equity_list()
        raw_rows = _records(frame)
        today = snapshot_date
        for raw in raw_rows:
            normalized = {_key(k): v for k, v in raw.items()}
            symbol = next((normalized.get(k) for k in ("symbol", "trading symbol", "ticker") if normalized.get(k)), None)
            series = next((normalized.get(k) for k in ("series", "security series") if normalized.get(k)), "EQ")
            if not symbol or str(series).strip().upper() != "EQ":
                continue
            isin = next((normalized.get(k) for k in ("isin number", "isin", "isin code") if normalized.get(k)), None)
            company = next((normalized.get(k) for k in ("name of company", "company name", "name") if normalized.get(k)), None)
            listing = next((normalized.get(k) for k in ("date of listing", "listing date") if normalized.get(k)), None)
            listing_date = None
            if listing:
                for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
                    try:
                        listing_date = datetime.strptime(str(listing)[:11], fmt).date()
                        break
                    except ValueError:
                        pass
            symbols.append({
                "snapshot_date": today, "symbol": str(symbol).strip().upper(), "series": "EQ",
                "company_name": str(company).strip() if company else None,
                "isin": str(isin).strip().upper() if isin else None,
                "listing_date": listing_date,
                "face_value": str(normalized.get("face value")) if normalized.get("face value") is not None else None,
                "paid_up_value": str(normalized.get("paid up value")) if normalized.get("paid up value") is not None else None,
                "market_lot": str(normalized.get("market lot")) if normalized.get("market lot") is not None else None,
                "source_name": "NSELIB_NSE_EQUITY_LIST",
                "raw_payload": {str(k): _json_safe(v) for k, v in raw.items()},
                "recorded_at": datetime.now(timezone.utc).replace(tzinfo=None),
            })
        # The upstream file can repeat symbols; preserve one row per symbol/series.
        symbols = list({(r["symbol"], r["series"]): r for r in symbols}.values())
    except Exception as exc:
        errors.append({"category": "EquityUniverse", "index": "equity_list", "error": str(exc)[:500]})
    if not rows and not symbols:
        detail = "; ".join(f"{e['category']}/{e['index']}: {e['error']}" for e in errors[:5])
        raise RuntimeError("NSE constituent sync returned no members. " + detail)
    return persist_snapshot(engine or make_engine(), rows, categories=categories, errors=errors,
                            snapshot_date=snapshot_date, symbols=symbols)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync NSE index constituents into NSE universe tables")
    parser.add_argument("--categories", default="SectoralIndices,BroadMarketIndices",
                        help="Comma-separated nselib categories: SectoralIndices,BroadMarketIndices,ThematicIndices,StrategyIndices")
    args = parser.parse_args()
    categories = [x.strip() for x in args.categories.split(",") if x.strip()]
    allowed = {"SectoralIndices", "BroadMarketIndices", "ThematicIndices", "StrategyIndices"}
    invalid = set(categories) - allowed
    if invalid:
        parser.error("Unsupported categories: " + ", ".join(sorted(invalid)))
    try:
        print(json.dumps(sync_nse_universe(categories=categories), indent=2, default=str))
    except Exception as exc:
        print(f"NSE universe sync failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
