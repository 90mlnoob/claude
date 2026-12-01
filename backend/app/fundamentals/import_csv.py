"""Import licensed/vendor fundamental CSV data with report-date point-in-time fields."""
from __future__ import annotations
import argparse, csv, hashlib
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from sqlalchemy import (Column, Date, DateTime, MetaData, Numeric, String, Table, insert, select, delete)
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from app.data.bhavcopy import make_engine

metadata=MetaData()
fundamentals=Table("security_fundamentals_quarterly",metadata,
 Column("symbol",String(32),primary_key=True),Column("fiscal_period_end",Date,primary_key=True),Column("reported_date",Date,primary_key=True),
 Column("quarterly_eps",Numeric(20,6)),Column("quarterly_eps_growth_yoy_pct",Numeric(12,4)),Column("sales_growth_yoy_pct",Numeric(12,4)),
 Column("annual_eps_growth_3y_pct",Numeric(12,4)),Column("return_on_equity_pct",Numeric(12,4)),Column("institutional_ownership_change_pct",Numeric(12,4)),
 Column("shares_outstanding_change_pct",Numeric(12,4)),Column("source_name",String(64),nullable=False),Column("source_reference",String(255)),Column("source_sha256",String(64)),Column("recorded_at",DateTime,nullable=False))
NUMERIC={"quarterly_eps","quarterly_eps_growth_yoy_pct","sales_growth_yoy_pct","annual_eps_growth_3y_pct","return_on_equity_pct","institutional_ownership_change_pct","shares_outstanding_change_pct"}

def import_csv(path: str, *, source_name="USER_CSV", source_reference=None):
 p=Path(path); raw=p.read_bytes(); digest=hashlib.sha256(raw).hexdigest(); rows=[]
 with p.open(encoding="utf-8-sig",newline="") as f:
  for n,r in enumerate(csv.DictReader(f),2):
   symbol=(r.get("symbol") or "").strip().upper()
   if not symbol: raise ValueError(f"Row {n}: symbol required")
   item={"symbol":symbol,"fiscal_period_end":date.fromisoformat(r["fiscal_period_end"]),"reported_date":date.fromisoformat(r["reported_date"]),
         "source_name":source_name,"source_reference":source_reference or p.name,"source_sha256":digest,"recorded_at":datetime.utcnow()}
   for field in NUMERIC:
    value=(r.get(field) or "").strip(); item[field]=Decimal(value) if value else None
   rows.append(item)
 engine=make_engine()
 with engine.begin() as conn:
  for item in rows:
   # MySQL/SQLite dialect upsert, preserving reported_date as point-in-time availability.
   if conn.dialect.name=="mysql":
    stmt=mysql_insert(fundamentals).values(**item); conn.execute(stmt.on_duplicate_key_update(**{k:getattr(stmt.inserted,k) for k in item if k not in {"symbol","fiscal_period_end","reported_date"}}))
   elif conn.dialect.name=="sqlite":
    stmt=sqlite_insert(fundamentals).values(**item); conn.execute(stmt.on_conflict_do_update(index_elements=["symbol","fiscal_period_end","reported_date"],set_={k:getattr(stmt.excluded,k) for k in item if k not in {"symbol","fiscal_period_end","reported_date"}}))
   else: conn.execute(insert(fundamentals).values(**item))
 return {"rows_imported":len(rows),"sha256":digest,"source":p.name}

if __name__=="__main__":
 ap=argparse.ArgumentParser(); ap.add_argument("--file",required=True); ap.add_argument("--source-name",default="USER_CSV"); args=ap.parse_args(); print(import_csv(args.file,source_name=args.source_name))
