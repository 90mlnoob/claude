"""Import official NSE sector-index daily OHLCV with a two-source history fallback.

Index constituent snapshots come from nselib.indices. Historical index bars use
nselib.capital_market.index_data first, then the Nifty Indices historical OHLC
endpoint when nselib returns incomplete or empty data. The importer persists
through the existing market_indices/index_ohlcv pipeline and is safe to rerun.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import tempfile
import json
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, func

from app.data.benchmark_data import import_index_file
from app.indicators.engine import index_ohlcv
from app.data.bhavcopy import make_engine


def _key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().lower()).strip()


def _records(frame: Any) -> list[dict[str, Any]]:
    if frame is None:
        return []
    if hasattr(frame, "reset_index"):
        try:
            frame = frame.reset_index()
        except Exception:
            pass
    if hasattr(frame, "to_dict"):
        try:
            return [dict(x) for x in frame.to_dict(orient="records")]
        except TypeError:
            pass
    if isinstance(frame, list):
        return [dict(x) for x in frame if isinstance(x, dict)]
    raise TypeError(f"Unsupported nselib index history result: {type(frame).__name__}")


def _date_value(value: Any) -> str:
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    raw = str(value).strip()
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(raw[:11], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Unrecognized index date: {raw}")


def _number(value: Any, *, required: bool = False):
    if value is None or str(value).strip() in {"", "-", "NA", "N/A", "nan"}:
        if required:
            raise ValueError("Required OHLC field is missing")
        return None
    return float(str(value).replace(",", "").replace("₹", "").strip())


def normalize_index_history(frame: Any) -> list[dict[str, Any]]:
    rows = _records(frame)
    output = []
    # nselib's capital_market.index_data() currently exposes NSE's
    # canonical column names (TIMESTAMP, OPEN_INDEX_VAL, HIGH_INDEX_VAL,
    # LOW_INDEX_VAL, CLOSE_INDEX_VAL, TRADED_QTY, TURN_OVER). Keep the
    # human-readable aliases too because older nselib releases used them.
    aliases = {
        "date": ("historical date", "index date", "date", "trade date", "timestamp", "index"),
        "open": ("open index value", "open index val", "open", "open index"),
        "high": ("high index value", "high index val", "high", "high index"),
        "low": ("low index value", "low index val", "low", "low index"),
        "close": ("closing index value", "close index value", "close index val", "close", "index value", "closing value"),
        "volume": ("volume", "shares traded", "total traded quantity", "traded qty"),
        "turnover": ("turn over", "turnover rs cr", "turnover rs cr ", "turnover", "turnover rs crore"),
    }
    for raw in rows:
        normalized = {_key(k): v for k, v in raw.items()}
        # Date can be a named index column after reset_index().
        selected = {field: next((normalized.get(_key(alias)) for alias in names
                                 if normalized.get(_key(alias)) is not None), None)
                    for field, names in aliases.items()}
        if selected["date"] is None:
            continue
        opn = _number(selected["open"], required=True)
        high = _number(selected["high"], required=True)
        low = _number(selected["low"], required=True)
        close = _number(selected["close"], required=True)
        if min(opn, high, low, close) <= 0 or low > min(opn, close) or high < max(opn, close) or low > high:
            raise ValueError(f"Invalid OHLC values for {_date_value(selected['date'])}")
        turnover = _number(selected["turnover"])
        turnover_header = next((_key(alias) for alias in aliases["turnover"]
                                if normalized.get(_key(alias)) is not None), "")
        if turnover is not None and (
            "cr" in turnover_header or "crore" in turnover_header or turnover_header == "turn over"
        ):
            # nselib's NSE index_data exposes TURN_OVER in Rs. Crore.
            turnover *= 10_000_000
        output.append({
            "date": _date_value(selected["date"]), "open": opn, "high": high,
            "low": low, "close": close,
            "volume": int(_number(selected["volume"])) if selected["volume"] is not None else "",
            "turnover": turnover if turnover is not None else "",
        })
    unique = {r["date"]: r for r in output}
    return [unique[k] for k in sorted(unique)]



_NIFTYINDICES_INDEX_NAMES = {
    "Nifty Chemicals": "NIFTY CHEMICALS",
    "Nifty Healthcare": "NIFTY HEALTHCARE",
    "Nifty Oil and Gas": "NIFTY OIL & GAS",
    "Nifty500 Healthcare": "NIFTY500 HEALTHCARE",
    "Nifty MidSmall IT & Telecom": "NIFTY MIDSMALL IT & TELECOM",
}


def _niftyindices_index_name(index_name: str) -> str:
    """Resolve the display names used by nselib to Nifty Indices API names."""
    return _NIFTYINDICES_INDEX_NAMES.get(index_name, index_name.upper())


def fetch_niftyindices_history_in_chunks(
    index_name: str, *, from_date: date, to_date: date,
    chunk_days: int = 365, opener=None,
) -> tuple[list[dict[str, Any]], int]:
    """Fetch official Nifty Indices price-index OHLC as a fallback to nselib.

    The Nifty Indices historical-data page uses an ASP.NET JSON endpoint.
    It provides OHLC but not volume or turnover. Requests are limited to
    one year, so long ranges are split into inclusive windows.
    """
    if chunk_days < 2 or chunk_days > 365:
        raise ValueError("chunk_days must be between 2 and 365")
    if to_date < from_date:
        raise ValueError("to_date must be on or after from_date")

    api_name = _niftyindices_index_name(index_name)
    open_url = opener or urllib.request.urlopen
    endpoint = (
        "https://www.niftyindices.com/Backpage.aspx/"
        "getHistoricaldatatabletoString"
    )
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-Requested-With": "XMLHttpRequest",
        "Origin": "https://www.niftyindices.com",
        "Referer": "https://www.niftyindices.com/reports/historical-data",
        "User-Agent": "Mozilla/5.0 (compatible; NSEMarketResearch/1.0)",
    }

    combined: dict[str, dict[str, Any]] = {}
    cursor = from_date
    chunks = 0
    while cursor <= to_date:
        window_days = min(chunk_days, (to_date - cursor).days + 1)
        chunk_end = cursor + timedelta(days=window_days - 1)
        start_text = cursor.strftime("%d-%b-%Y")
        end_text = chunk_end.strftime("%d-%b-%Y")
        cinfo = (
            "{'name':'" + api_name + "','startDate':'" + start_text
            + "','endDate':'" + end_text + "','indexName':'" + api_name + "'}"
        )
        body = json.dumps({"cinfo": cinfo}).encode("utf-8")
        request = urllib.request.Request(
            endpoint, data=body, headers=headers, method="POST"
        )
        with open_url(request, timeout=45) as response:
            payload = json.loads(response.read().decode("utf-8"))

        # The endpoint has returned both ASP.NET's {"d": "..."} wrapper
        # and a direct JSON array in different deployments.
        if isinstance(payload, dict) and "d" in payload:
            payload = payload["d"]
            if isinstance(payload, str):
                payload = json.loads(payload) if payload not in {"", "false"} else []
        if payload is None or payload is False:
            payload = []
        if not isinstance(payload, list):
            raise ValueError(
                f"Nifty Indices returned an unexpected payload for {index_name}: "
                f"{type(payload).__name__}"
            )

        rows = normalize_index_history(payload)
        for row in rows:
            row_date = date.fromisoformat(row["date"])
            if row_date < cursor or row_date > chunk_end:
                raise ValueError(
                    f"Nifty Indices returned {row['date']} outside requested "
                    f"window {cursor.isoformat()} to {chunk_end.isoformat()}"
                )
            combined[row["date"]] = row
        chunks += 1
        cursor = chunk_end + timedelta(days=1)

    return [combined[key] for key in sorted(combined)], chunks


def _index_code(index_name: str) -> str:
    slug = re.sub(r"[^A-Z0-9]+", "_", index_name.upper()).strip("_")
    code = slug if slug.startswith("NIFTY") else f"NIFTY_{slug}"
    if len(code) > 64:
        raise ValueError(f"Canonical NSE index code exceeds 64 characters: {code}")
    return code


def _effective_index_start(requested_from: date, latest_existing: date | None, *,
                           full_history: bool) -> date:
    """Choose the fetch start without letting existing rows block explicit backfills."""
    if full_history or latest_existing is None:
        return requested_from
    return max(requested_from, latest_existing - timedelta(days=10))


def fetch_index_history_in_chunks(capital_market: Any, *, index_name: str,
                                    from_date: date, to_date: date,
                                    chunk_days: int = 60) -> tuple[list[dict[str, Any]], int]:
    """Fetch index history in short inclusive windows to avoid NSE's silent ~70-row cap.

    nselib internally splits requests at one-year boundaries, but NSE may still
    return only about 70 rows per request. A 60-calendar-day window has at most
    about 44 weekdays, safely below that observed limit.
    """
    if chunk_days < 2:
        raise ValueError("chunk_days must be at least 2")
    if to_date < from_date:
        raise ValueError("to_date must be on or after from_date")

    cursor = from_date
    combined: dict[str, dict[str, Any]] = {}
    chunks = 0
    has_started = False
    while cursor <= to_date:
        remaining_days = (to_date - cursor).days
        # nselib skips a one-calendar-day request. For a range containing
        # only one date, query the preceding day too and retain the target date.
        if remaining_days == 0:
            request_start = cursor - timedelta(days=1)
            chunk_end = cursor
        else:
            request_start = cursor
            window_days = min(chunk_days, remaining_days + 1)
            # Prefer a 61-day window over leaving an unrequestable one-day tail.
            if remaining_days + 1 - window_days == 1:
                window_days += 1
            chunk_end = cursor + timedelta(days=window_days - 1)
        frame = capital_market.index_data(
            index=index_name,
            from_date=request_start.strftime("%d-%m-%Y"),
            to_date=chunk_end.strftime("%d-%m-%Y"),
        )
        rows = normalize_index_history(frame)
        chunks += 1

        requested_rows = []
        for row in rows:
            row_date = date.fromisoformat(row["date"])
            if row_date < request_start or row_date > chunk_end:
                raise ValueError(
                    f"{index_name}: API returned {row['date']} outside requested "
                    f"window {request_start.isoformat()} to {chunk_end.isoformat()}"
                )
            if cursor <= row_date <= chunk_end:
                requested_rows.append(row)
                combined[row["date"]] = row
        rows = requested_rows

        if rows:
            has_started = True
        elif has_started:
            raise ValueError(
                f"{index_name}: no history returned for window "
                f"{cursor.isoformat()} to {chunk_end.isoformat()} after history had begun"
            )
        cursor = chunk_end + timedelta(days=1)

    return [combined[k] for k in sorted(combined)], chunks


def sync_sector_index_history(*, from_date: date, to_date: date, engine=None,
                              index_names: list[str] | None = None,
                              full_history: bool = False) -> dict[str, Any]:
    try:
        from nselib import capital_market, indices  # type: ignore
    except ImportError as exc:
        raise RuntimeError("nselib is required. Install with: pip install -e '.[data]'") from exc
    engine = engine or make_engine()
    names = index_names
    if names is None:
        names = list(indices.index_list(index_category="SectoralIndices"))
    results, errors = [], []
    for name in names:
        try:
            code = _index_code(name)
            with engine.connect() as conn:
                latest_existing = conn.execute(
                    select(func.max(index_ohlcv.c.trade_date)).where(index_ohlcv.c.index_code == code)
                ).scalar_one_or_none()
            index_from = _effective_index_start(
                from_date, latest_existing, full_history=full_history
            )
            nselib_error = None
            try:
                rows, chunks = fetch_index_history_in_chunks(
                    capital_market, index_name=name,
                    from_date=index_from, to_date=to_date,
                )
                if not rows:
                    raise ValueError("No historical index rows returned")
                source_provider = "nselib"
            except Exception as exc:
                # A second official source is used only when nselib cannot
                # provide a complete, valid OHLC history for this index.
                nselib_error = exc
                rows, chunks = fetch_niftyindices_history_in_chunks(
                    name, from_date=index_from, to_date=to_date,
                )
                if not rows:
                    raise ValueError(
                        f"nselib failed ({nselib_error}); Nifty Indices returned no rows"
                    )
                source_provider = "niftyindices"
            with tempfile.NamedTemporaryFile(
                "w", newline="", suffix=".csv", prefix=f"{source_provider}_",
                encoding="utf-8", delete=False
            ) as handle:
                writer = csv.DictWriter(handle, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
                writer.writeheader()
                writer.writerows(rows)
                temp_path = Path(handle.name)
            try:
                imported = import_index_file(engine, temp_path, index_code=code,
                                             index_name=name, is_benchmark=False)
            finally:
                temp_path.unlink(missing_ok=True)
            results.append({"index_name": name, "index_code": code,
                            "from_date": index_from.isoformat(), "chunks_fetched": chunks,
                            "source_provider": source_provider, **imported})
        except Exception as exc:
            errors.append({"index_name": name, "error": str(exc)[:500]})
    if not results:
        raise RuntimeError("No sector index history imported. " + "; ".join(e["index_name"] + ": " + e["error"] for e in errors[:5]))
    return {"from_date": from_date.isoformat(), "to_date": to_date.isoformat(),
            "indices_imported": len(results), "indices_failed": len(errors),
            "results": results, "errors": errors}



def sync_nifty50_history(*, from_date: date, to_date: date, engine=None) -> dict[str, Any]:
    """Fetch and upsert NIFTY 50 history through nselib as the canonical RS benchmark."""
    try:
        from nselib import capital_market  # type: ignore
    except ImportError as exc:
        raise RuntimeError("nselib is required. Install with: pip install -e '.[data]'") from exc
    engine = engine or make_engine()
    rows, chunks = fetch_index_history_in_chunks(
        capital_market, index_name="NIFTY 50",
        from_date=from_date, to_date=to_date,
    )
    if not rows:
        raise RuntimeError("nselib returned no NIFTY 50 history")
    with tempfile.NamedTemporaryFile("w", newline="", suffix=".csv", encoding="utf-8", delete=False) as handle:
        writer = csv.DictWriter(handle, fieldnames=["date", "open", "high", "low", "close", "volume", "turnover"])
        writer.writeheader()
        writer.writerows(rows)
        temp_path = Path(handle.name)
    try:
        imported = import_index_file(
            engine, temp_path, index_code="NIFTY_50",
            index_name="Nifty 50", is_benchmark=True,
        )
    finally:
        temp_path.unlink(missing_ok=True)
    return {"index_code": "NIFTY_50", "from_date": from_date.isoformat(),
            "to_date": to_date.isoformat(), "chunks_fetched": chunks, **imported}


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync official NSE sector-index OHLCV via nselib")
    parser.add_argument("--from-date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--to-date", default=date.today().isoformat(), help="YYYY-MM-DD")
    parser.add_argument("--indices", default=None, help="Optional comma-separated exact NSE sector index names")
    parser.add_argument(
        "--full-history", action="store_true",
        help="Ignore existing index history and fetch the entire requested date range",
    )
    args = parser.parse_args()
    try:
        names = [x.strip() for x in args.indices.split(",") if x.strip()] if args.indices else None
        result = sync_sector_index_history(
            from_date=date.fromisoformat(args.from_date),
            to_date=date.fromisoformat(args.to_date),
            index_names=names,
            full_history=args.full_history,
        )
        print(result)
    except Exception as exc:
        print(f"Sector index history sync failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
