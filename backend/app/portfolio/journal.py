"""Persistent manual trade journal and portfolio accounting primitives."""
from __future__ import annotations
from datetime import date, datetime
from sqlalchemy import (BigInteger, Column, Date, DateTime, Integer, MetaData,
                        Numeric, String, Text, Table)

metadata = MetaData()
paper_trades = Table(
    "paper_trades", metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("symbol", String(32), nullable=False, index=True),
    Column("side", String(8), nullable=False, default="LONG"),
    Column("entry_date", Date, nullable=False),
    Column("entry_price", Numeric(18, 4), nullable=False),
    Column("quantity", Integer, nullable=False),
    Column("initial_stop", Numeric(18, 4), nullable=False),
    Column("target_price", Numeric(18, 4)),
    Column("sector", String(64)),
    Column("broker_code", String(16)),
    Column("fees_inr", Numeric(18, 2), nullable=False, default=0),
    Column("status", String(12), nullable=False, default="OPEN", index=True),
    Column("exit_date", Date),
    Column("exit_price", Numeric(18, 4)),
    Column("notes", Text),
    Column("created_at", DateTime, nullable=False),
    Column("updated_at", DateTime, nullable=False),
)


def validate_open_trade(payload: dict) -> dict:
    symbol = str(payload.get("symbol", "")).strip().upper()
    if not symbol or len(symbol) > 32:
        raise ValueError("symbol is required and must be at most 32 characters")
    try:
        entry = float(payload["entry_price"])
        stop = float(payload["initial_stop"])
        qty = int(payload["quantity"])
        entry_day = date.fromisoformat(str(payload["entry_date"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("entry_date (YYYY-MM-DD), entry_price, initial_stop and quantity are required") from exc
    if entry <= 0 or stop <= 0 or stop >= entry:
        raise ValueError("For a long cash-equity trade, prices must be positive and stop below entry")
    if qty <= 0:
        raise ValueError("quantity must be a positive integer")
    target_raw = payload.get("target_price")
    target = float(target_raw) if target_raw not in (None, "") else None
    if target is not None and target <= entry:
        raise ValueError("target_price must be above entry_price")
    broker = str(payload.get("broker_code", "")).upper().strip()
    if broker and broker not in {"ZERODHA", "GROWW", "OTHER"}:
        raise ValueError("broker_code must be ZERODHA, GROWW, OTHER or blank")
    fees = float(payload.get("fees_inr", 0) or 0)
    if fees < 0:
        raise ValueError("fees_inr cannot be negative")
    return {"symbol": symbol, "side": "LONG", "entry_date": entry_day,
            "entry_price": entry, "quantity": qty, "initial_stop": stop,
            "target_price": target, "sector": (str(payload["sector"]).strip()[:64] if payload.get("sector") else None),
            "broker_code": (str(payload["broker_code"]).upper() if payload.get("broker_code") else None),
            "fees_inr": float(payload.get("fees_inr", 0) or 0),
            "notes": str(payload.get("notes", ""))[:4000] or None}


def serialize_trade(row: dict, mark_price: float | None = None) -> dict:
    data = dict(row)
    for key, value in list(data.items()):
        if hasattr(value, "isoformat"):
            data[key] = value.isoformat()
        elif hasattr(value, "as_tuple"):
            data[key] = float(value)
    entry = float(row["entry_price"])
    qty = int(row["quantity"])
    if row["status"] == "OPEN" and mark_price is not None:
        data["mark_price"] = round(mark_price, 4)
        data["unrealized_pnl_inr"] = round((mark_price-entry)*qty, 2)
        data["market_value_inr"] = round(mark_price*qty, 2)
        data["open_risk_inr"] = round(max(0.0, entry-float(row["initial_stop"]))*qty, 2)
    elif row["status"] == "CLOSED" and row["exit_price"] is not None:
        data["realized_pnl_inr"] = round((float(row["exit_price"])-entry)*qty, 2)
    return data
