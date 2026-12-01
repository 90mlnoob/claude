"""Read-only SQL access for all downstream market-data consumers."""
from datetime import date
from sqlalchemy import Engine, select
from app.data.bhavcopy import daily_ohlcv


class MarketDataRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def history(self, symbol: str, *, start: date | None = None, end: date | None = None,
                series: str = "EQ", limit: int = 600) -> list[dict]:
        """Return bars from SQL only; no downloader or filesystem fallback exists here."""
        stmt = select(daily_ohlcv).where(
            daily_ohlcv.c.symbol == symbol.upper(), daily_ohlcv.c.series == series.upper()
        )
        if start:
            stmt = stmt.where(daily_ohlcv.c.trade_date >= start)
        if end:
            stmt = stmt.where(daily_ohlcv.c.trade_date <= end)
        stmt = stmt.order_by(daily_ohlcv.c.trade_date.desc()).limit(limit)
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(stmt).mappings().all()]

    def latest_session(self) -> date | None:
        stmt = select(daily_ohlcv.c.trade_date).order_by(daily_ohlcv.c.trade_date.desc()).limit(1)
        with self.engine.connect() as conn:
            return conn.execute(stmt).scalar_one_or_none()
