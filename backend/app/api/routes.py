from datetime import date
from functools import lru_cache

from fastapi import APIRouter, HTTPException

from app.core.config import get_settings
from app.core.schemas import HealthResponse, RiskProfileResponse

router = APIRouter()


@lru_cache(maxsize=1)
def _market_engine():
    from app.data.bhavcopy import make_engine
    return make_engine()


def _benchmark_index_code() -> str:
    return get_settings().benchmark_index_code.strip().upper()


@router.get("/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        environment=settings.environment,
        market_universe=settings.market_universe,
        trading_enabled=False,
    )


@router.get("/api/v1/config/risk-profile", response_model=RiskProfileResponse, tags=["configuration"])
def risk_profile() -> RiskProfileResponse:
    settings = get_settings()
    return RiskProfileResponse(
        base_capital_inr=settings.base_capital_inr,
        risk_per_trade_pct=settings.risk_per_trade_pct,
        planned_risk_amount_inr=settings.base_capital_inr * settings.risk_per_trade_pct / 100,
        execution_mode="manual_only",
    )


@router.get("/api/v1/indicators/{symbol}", tags=["market-data"])
def latest_indicators(
    symbol: str,
    series: str = "EQ",
    as_of: date | None = None,
):
    """Return the latest stored SQL indicator snapshot for a symbol."""
    from sqlalchemy import select
    from app.indicators.engine import indicator_snapshots

    stmt = select(indicator_snapshots).where(
        indicator_snapshots.c.symbol == symbol.upper(),
        indicator_snapshots.c.series == series.upper(),
    )
    if as_of:
        stmt = stmt.where(indicator_snapshots.c.trade_date <= as_of)
    stmt = stmt.order_by(indicator_snapshots.c.trade_date.desc()).limit(1)
    with _market_engine().connect() as conn:
        row = conn.execute(stmt).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="No indicator snapshot found for this symbol")
    return {
        key: (value.isoformat() if hasattr(value, "isoformat")
              else float(value) if hasattr(value, "as_tuple") else value)
        for key, value in dict(row).items()
    }


@router.get("/api/v1/strategies/{strategy_code}/signals", tags=["strategies"])
def strategy_signals(
    strategy_code: str,
    series: str = "EQ",
    as_of: date | None = None,
    status: str | None = None,
    limit: int = 200,
):
    """Return stored strategy results for the latest available signal date."""
    from sqlalchemy import func, select
    from app.strategies.engine import strategy_signals as signals

    aliases = {
        "MINERVINI": "MINERVINI_TREND_TEMPLATE",
        "WEINSTEIN": "WEINSTEIN_STAGE_ANALYSIS",
        "TRADERLION_RS": "TRADERLION_RS_LEADERSHIP",
        "TRADERLION_RS_LEADERSHIP": "TRADERLION_RS_LEADERSHIP",
        "VCP": "VCP_BREAKOUT",
        "VCP_BREAKOUT": "VCP_BREAKOUT",
    }
    code = aliases.get(strategy_code.upper(), strategy_code.upper())
    if code not in aliases.values():
        raise HTTPException(status_code=404, detail="Unknown strategy code")
    if limit < 1 or limit > 1000:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 1000")

    filters = [signals.c.strategy_code == code, signals.c.series == series.upper()]
    if as_of:
        filters.append(signals.c.signal_date <= as_of)
    with _market_engine().connect() as conn:
        latest_date = conn.execute(
            select(func.max(signals.c.signal_date)).where(*filters)
        ).scalar_one_or_none()
        if latest_date is None:
            raise HTTPException(status_code=404, detail="No stored signals found for this strategy")
        rows_stmt = select(signals).where(
            *filters, signals.c.signal_date == latest_date
        )
        if status:
            rows_stmt = rows_stmt.where(signals.c.status == status.upper())
        rows_stmt = rows_stmt.order_by(signals.c.score.desc(), signals.c.symbol).limit(limit)
        rows = conn.execute(rows_stmt).mappings().all()

    def safe(value):
        if hasattr(value, "isoformat"):
            return value.isoformat()
        if hasattr(value, "as_tuple"):
            return float(value)
        return value

    return {
        "strategy_code": code,
        "series": series.upper(),
        "signal_date": latest_date.isoformat(),
        "count": len(rows),
        "signals": [{key: safe(value) for key, value in dict(row).items()} for row in rows],
    }


@router.get("/api/v1/market/regime", tags=["market-context"])
def market_regime(as_of: date | None = None, series: str = "EQ"):
    """Market breadth/regime from the stored investable stock indicator universe."""
    from sqlalchemy import select, func
    from app.indicators.engine import indicator_snapshots
    from app.market.regime import calculate_daily_breadth, classify_regime
    benchmark_code = _benchmark_index_code()
    # Find the latest eligible date in SQL, then fetch only that date's cross-section.
    # The previous implementation loaded the entire multi-year indicator history into
    # Python on every dashboard refresh, making the UI appear stuck on "Loading".
    with _market_engine().connect() as conn:
        latest = conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(
            indicator_snapshots.c.series == series.upper(),
            indicator_snapshots.c.trade_date <= as_of if as_of else True,
        )).scalar_one_or_none()
        if latest is None:
            raise HTTPException(404, "No indicator history available")
        day_rows = conn.execute(select(indicator_snapshots).where(
            indicator_snapshots.c.series == series.upper(),
            indicator_snapshots.c.trade_date == latest,
        ).order_by(indicator_snapshots.c.symbol)).mappings().all()
        from app.indicators.engine import index_ohlcv
        idx=conn.execute(select(index_ohlcv).where(index_ohlcv.c.index_code==benchmark_code,
            index_ohlcv.c.trade_date<=latest).order_by(index_ohlcv.c.trade_date)).mappings().all()
    breadth=calculate_daily_breadth([dict(r) for r in day_rows])[0]
    index_above_50=index_above_200=None
    if len(idx)>=200 and (latest-idx[-1]["trade_date"]).days<=7:
        closes=[float(x["close"]) for x in idx]; index_above_50=closes[-1]>sum(closes[-50:])/50; index_above_200=closes[-1]>sum(closes[-200:])/200
    regime=classify_regime(pct_above_50=breadth["pct_above_50"],pct_above_150=breadth["pct_above_150"],pct_above_200=breadth["pct_above_200"],index_above_50=index_above_50,index_above_200=index_above_200)
    return {"as_of":latest.isoformat(),"series":series.upper(),"universe_basis":"available historical EQ snapshots; not yet a fully reconstructed point-in-time constituent universe","universe_count":breadth["universe_count"],**breadth,**regime}


@router.get("/api/v1/market/sector-rotation", tags=["market-context"])
def sector_rotation(as_of: date | None = None, index_prefix: str = "NIFTY_"):
    from sqlalchemy import select
    from app.indicators.engine import index_ohlcv
    from app.market.sector_rotation import rank_sector_indices
    benchmark_code = _benchmark_index_code()
    stmt=select(index_ohlcv).where(index_ohlcv.c.index_code.like(index_prefix+"%"))
    if as_of: stmt=stmt.where(index_ohlcv.c.trade_date<=as_of)
    stmt=stmt.order_by(index_ohlcv.c.index_code,index_ohlcv.c.trade_date)
    with _market_engine().connect() as conn:
        rows=conn.execute(stmt).mappings().all()
        if not rows: raise HTTPException(404,"No configured sector index history found; import sector indices first")
        effective_date=as_of or max(r["trade_date"] for r in rows)
        benchmark=conn.execute(select(index_ohlcv).where(index_ohlcv.c.index_code==benchmark_code,index_ohlcv.c.trade_date<=effective_date).order_by(index_ohlcv.c.trade_date)).mappings().all()
    benchmark_returns={}
    closes=[float(x["close"]) for x in benchmark]
    for period in (63,126,252):
        if len(closes)>period: benchmark_returns[period]=(closes[-1]/closes[-1-period]-1)*100
    sectors=rank_sector_indices(rows,as_of=effective_date,benchmark_returns=benchmark_returns)
    return {"as_of":effective_date.isoformat(),"ranking_basis":f"relative to {benchmark_code} when benchmark history is available","sectors":sectors}


@router.get("/api/v1/fundamentals/{symbol}/can-slim", tags=["fundamentals"])
def can_slim(symbol: str, as_of: date | None = None):
    from sqlalchemy import MetaData, Table, select
    from app.fundamentals.can_slim import evaluate_can_slim
    t=Table("security_fundamentals_quarterly",MetaData(),autoload_with=_market_engine())
    cutoff=as_of or date.today()
    stmt=select(t).where(t.c.symbol==symbol.upper(),t.c.reported_date<=cutoff).order_by(t.c.reported_date.desc(),t.c.fiscal_period_end.desc()).limit(1)
    with _market_engine().connect() as conn: row=conn.execute(stmt).mappings().first()
    if row is None: raise HTTPException(404,"No fundamentals reported by requested as-of date")
    data=dict(row); data.pop("source_reference",None); data.pop("source_name",None); data.pop("recorded_at",None)
    result=evaluate_can_slim(data)
    return {"symbol":symbol.upper(),"reported_date":data["reported_date"].isoformat(),"fiscal_period_end":data["fiscal_period_end"].isoformat(),**result}


@router.get("/api/v1/ipo/listings", tags=["ipo"])
def ipo_listings(as_of: date | None = None, board: str | None = None, limit: int = 200):
    from sqlalchemy import MetaData, Table, select, func
    from app.data.bhavcopy import daily_ohlcv
    engine=_market_engine(); meta=MetaData()
    listings=Table("security_listings",meta,autoload_with=engine)
    if limit<1 or limit>1000: raise HTTPException(400,"limit must be between 1 and 1000")
    cutoff=as_of or date.today()
    stmt=select(listings).where(listings.c.listing_date.is_not(None),listings.c.listing_date<=cutoff)
    if board: stmt=stmt.where(listings.c.market_board==board.upper())
    stmt=stmt.order_by(listings.c.listing_date.desc()).limit(limit)
    with engine.connect() as conn:
        rows=conn.execute(stmt).mappings().all(); output=[]
        for row in rows:
            count=conn.execute(select(func.count()).select_from(daily_ohlcv).where(daily_ohlcv.c.symbol==row["symbol"],daily_ohlcv.c.series==row["series"],daily_ohlcv.c.trade_date>=row["listing_date"],daily_ohlcv.c.trade_date<=cutoff)).scalar_one()
            output.append({"symbol":row["symbol"],"series":row["series"],"listing_date":row["listing_date"].isoformat(),"market_board":row["market_board"],"listing_status":row["listing_status"],"history_observations":count,"history_status":"SUFFICIENT" if count>=20 else "INSUFFICIENT_HISTORY"})
    return {"as_of":cutoff.isoformat(),"count":len(output),"listings":output}


@router.post("/api/v1/risk/trade-plan", tags=["risk"])
def trade_plan(payload: dict):
    from app.risk.portfolio import build_trade_plan
    from app.core.config import get_settings
    settings=get_settings()
    try:
        allowed={"symbol","capital_inr","risk_pct","entry_price","stop_price","target_price","open_positions","sector","max_positions","max_heat_pct","max_sector_exposure_pct","liquidity_avg_turnover_inr","max_participation_pct"}
        args={k:v for k,v in payload.items() if k in allowed}
        args.setdefault("capital_inr",settings.base_capital_inr); args.setdefault("risk_pct",settings.risk_per_trade_pct)
        return build_trade_plan(**args)
    except (TypeError,ValueError) as exc: raise HTTPException(400,str(exc)) from exc


@router.post("/api/v1/backtests/run", tags=["backtesting"])
def backtest_run(payload: dict):
    from sqlalchemy import select
    from app.data.bhavcopy import daily_ohlcv
    from app.indicators.engine import indicator_snapshots
    from app.strategies.engine import strategy_signals
    from app.backtesting.engine import run_backtest
    from app.strategies.config import load_strategy_config
    strategy=(payload.get("strategy_code") or "VCP_BREAKOUT").upper(); series=(payload.get("series") or "EQ").upper()
    start=payload.get("start_date"); end=payload.get("end_date")
    try:
        start_d=date.fromisoformat(start); end_d=date.fromisoformat(end)
        if start_d>end_d: raise ValueError("start_date must be <= end_date")
    except (TypeError,ValueError) as exc: raise HTTPException(400,"Valid start_date and end_date are required") from exc
    aliases={"VCP":"VCP_BREAKOUT","TRADERLION_RS":"TRADERLION_RS_LEADERSHIP","MINERVINI":"MINERVINI_TREND_TEMPLATE"}
    strategy=aliases.get(strategy,strategy)
    with _market_engine().connect() as conn:
        sig=conn.execute(select(strategy_signals.c.symbol,strategy_signals.c.signal_date,strategy_signals.c.status).where(strategy_signals.c.strategy_code==strategy,strategy_signals.c.series==series,strategy_signals.c.signal_date>=start_d,strategy_signals.c.signal_date<=end_d)).mappings().all()
        syms=list({x["symbol"] for x in sig})
        if not syms: raise HTTPException(404,"No strategy signals found in selected range")
        bars=conn.execute(select(daily_ohlcv).where(daily_ohlcv.c.series==series,daily_ohlcv.c.symbol.in_(syms),daily_ohlcv.c.trade_date>=start_d,daily_ohlcv.c.trade_date<=end_d).order_by(daily_ohlcv.c.trade_date,daily_ohlcv.c.symbol)).mappings().all()
        ind=conn.execute(select(indicator_snapshots.c.trade_date,indicator_snapshots.c.symbol,indicator_snapshots.c.atr_14).where(indicator_snapshots.c.series==series,indicator_snapshots.c.symbol.in_(syms),indicator_snapshots.c.trade_date>=start_d,indicator_snapshots.c.trade_date<=end_d)).mappings().all()
    atr={(x["trade_date"],x["symbol"]):x["atr_14"] for x in ind}
    bars=[{**dict(b),"atr_14":atr.get((b["trade_date"],b["symbol"]))} for b in bars]
    try:
        result=run_backtest(bars,[{"symbol":s["symbol"],"signal_date":s["signal_date"],"status":s["status"]} for s in sig],
            initial_capital=float(payload.get("initial_capital_inr",get_settings().base_capital_inr)),risk_pct=float(payload.get("risk_pct",1.0)),
            stop_atr_multiple=float(payload.get("stop_atr_multiple",2.0)),reward_risk=float(payload.get("reward_risk",2.0)),
            max_holding_sessions=int(payload.get("max_holding_sessions",40)),
            round_trip_cost_pct=float(payload.get("round_trip_cost_pct",load_strategy_config().get("backtesting",{}).get("round_trip_cost_pct",0.5))),
            sell_tax_bps=float(payload.get("sell_tax_bps",0)),max_positions=int(payload.get("max_positions",8)),max_portfolio_heat_pct=float(payload.get("max_portfolio_heat_pct",6.0)))
    except (ValueError,TypeError) as exc: raise HTTPException(400,str(exc)) from exc
    result.update({"strategy_code":strategy,"series":series,"start_date":start_d.isoformat(),"end_date":end_d.isoformat()})
    # Persist reproducible run metadata and assumptions; full trades/equity remain in response.
    from sqlalchemy import MetaData, Table, Column, BigInteger, Date, DateTime, String, Numeric, JSON, insert
    from datetime import datetime, timezone
    runs=Table("research_backtest_runs",MetaData(),
        Column("id",BigInteger,primary_key=True,autoincrement=True),Column("strategy_code",String(48)),
        Column("start_date",Date),Column("end_date",Date),Column("series",String(8)),
        Column("initial_capital_inr",Numeric(20,2)),Column("parameters_json",JSON),Column("metrics_json",JSON),
        Column("status",String(24)),Column("created_at",DateTime))
    params={k:v for k,v in payload.items() if k not in {"start_date","end_date","strategy_code","series"}}
    metrics={k:v for k,v in result.items() if k not in {"trades","equity_curve"}}
    with _market_engine().begin() as conn:
        inserted=conn.execute(insert(runs).values(strategy_code=strategy,start_date=start_d,end_date=end_d,
            series=series,initial_capital_inr=float(result["initial_capital_inr"]),parameters_json=params,
            metrics_json=metrics,status="COMPLETED",created_at=datetime.now(timezone.utc).replace(tzinfo=None)))
        result["backtest_run_id"]=inserted.inserted_primary_key[0]
    return result


@router.get("/api/v1/dashboard/morning-report", tags=["dashboard"])
def morning_report(as_of: date | None = None, series: str = "EQ"):
    """Compact read-only daily research brief assembled from persisted calculations."""
    from sqlalchemy import select, func
    from app.indicators.engine import indicator_snapshots
    from app.strategies.engine import strategy_signals as signals
    cutoff=as_of or date.today()
    with _market_engine().connect() as conn:
        latest=conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(
            indicator_snapshots.c.series==series.upper(),indicator_snapshots.c.trade_date<=cutoff)).scalar_one_or_none()
        if latest is None: raise HTTPException(404,"No indicator snapshots available for report date")
        strategy_codes=["MINERVINI_TREND_TEMPLATE","TRADERLION_RS_LEADERSHIP","VCP_BREAKOUT","WEINSTEIN_STAGE_ANALYSIS"]
        signal_counts={}
        top_signals={}
        for code in strategy_codes:
            rows=conn.execute(select(signals.c.symbol,signals.c.status,signals.c.score,signals.c.explanation,signals.c.conditions_json).where(
                signals.c.strategy_code==code,signals.c.series==series.upper(),signals.c.signal_date==latest).order_by(signals.c.score.desc()).limit(20)).mappings().all()
            signal_counts[code]={"rows":len(rows),"statuses":{}}
            for row in rows: signal_counts[code]["statuses"][row["status"]]=signal_counts[code]["statuses"].get(row["status"],0)+1
            top_signals[code]=[{"symbol":r["symbol"],"status":r["status"],"score":float(r["score"]) if r["score"] is not None else None,"explanation":r["explanation"],"conditions":r["conditions_json"]} for r in rows]
    try: regime=market_regime(as_of=latest,series=series)
    except HTTPException as exc: regime={"regime":"NOT_EVALUABLE","detail":exc.detail}
    try: sectors=sector_rotation(as_of=latest)
    except HTTPException as exc: sectors={"sectors":[],"detail":exc.detail}
    return {"report_date":latest.isoformat(),"universe":series.upper(),"market_regime":regime,
        "sector_rotation":sectors,"strategy_signal_counts":signal_counts,"top_signals":top_signals,
        "execution_mode":"MANUAL_ONLY","disclaimer":"Research output, not investment advice or an order instruction."}


@router.get("/api/v1/data/freshness", tags=["data-quality"])
def data_freshness(series: str = "EQ"):
    from sqlalchemy import select, func
    from app.data.bhavcopy import daily_ohlcv
    from app.indicators.engine import indicator_snapshots, index_ohlcv
    benchmark_code = _benchmark_index_code()
    with _market_engine().connect() as conn:
        bar_date=conn.execute(select(func.max(daily_ohlcv.c.trade_date)).where(daily_ohlcv.c.series==series.upper())).scalar_one_or_none()
        indicator_date=conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(indicator_snapshots.c.series==series.upper())).scalar_one_or_none()
        count=conn.execute(select(func.count()).select_from(daily_ohlcv).where(daily_ohlcv.c.series==series.upper(),daily_ohlcv.c.trade_date==bar_date)).scalar_one() if bar_date else 0
        benchmark_date=conn.execute(select(func.max(index_ohlcv.c.trade_date)).where(index_ohlcv.c.index_code==benchmark_code)).scalar_one_or_none()
        benchmark_count=conn.execute(select(func.count()).select_from(index_ohlcv).where(index_ohlcv.c.index_code==benchmark_code)).scalar_one()
    stale=bar_date is None or indicator_date is None or indicator_date<bar_date
    return {"series":series.upper(),"latest_ohlcv_date":bar_date.isoformat() if bar_date else None,
        "latest_indicator_date":indicator_date.isoformat() if indicator_date else None,"latest_session_rows":count,
        "benchmark_code":benchmark_code,"benchmark_rows":int(benchmark_count),
        "benchmark_latest_date":benchmark_date.isoformat() if benchmark_date else None,
        "indicators_behind_market_data":bool(stale),"status":"STALE_OR_MISSING" if stale else "CURRENT",
        "note":"Calendar-aware session staleness requires the exchange trading_calendar to be populated."}


@router.get("/api/v1/screener", tags=["dashboard","strategies"])
def composite_screener(as_of: date | None = None, series: str = "EQ", limit: int = 100,
                       min_turnover_inr: float = 20_000_000, include_rejected: bool = False):
    """Coverage-aware composite screen. Sector and R:R stay unknown without mapped data/plans."""
    from sqlalchemy import select, func, MetaData, Table
    from sqlalchemy.exc import SQLAlchemyError
    from app.indicators.engine import indicator_snapshots
    from app.strategies.engine import strategy_signals as signals
    from app.strategies.scoring import score_candidate
    if limit<1 or limit>500: raise HTTPException(400,"limit must be between 1 and 500")
    engine=_market_engine()
    with engine.connect() as conn:
        latest=conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(
            indicator_snapshots.c.series==series.upper(),indicator_snapshots.c.trade_date<=as_of if as_of else True)).scalar_one_or_none()
        if latest is None: raise HTTPException(404,"No indicator snapshots available")
        snaps=conn.execute(select(indicator_snapshots).where(indicator_snapshots.c.series==series.upper(),indicator_snapshots.c.trade_date==latest)).mappings().all()
        signal_map={}
        codes={"MINERVINI":"MINERVINI_TREND_TEMPLATE","TRADERLION_RS":"TRADERLION_RS_LEADERSHIP","VCP":"VCP_BREAKOUT","WEINSTEIN":"WEINSTEIN_STAGE_ANALYSIS"}
        for short,code in codes.items():
            rows=conn.execute(select(signals.c.symbol,signals.c.status,signals.c.score).where(
                signals.c.strategy_code==code,signals.c.series==series.upper(),signals.c.signal_date==latest)).mappings().all()
            signal_map[short]={r["symbol"]:dict(r) for r in rows}
        fundamentals_map={}
        try:
            fundamentals=Table("security_fundamentals_quarterly",MetaData(),autoload_with=conn)
            frows=conn.execute(select(fundamentals).where(fundamentals.c.reported_date<=latest).order_by(
                fundamentals.c.symbol,fundamentals.c.reported_date.desc(),fundamentals.c.fiscal_period_end.desc())).mappings().all()
            for row in frows: fundamentals_map.setdefault(row["symbol"],dict(row))
        except SQLAlchemyError:
            # The core screen still runs without fundamental data; CAN SLIM is unknown.
            fundamentals_map={}
    try: regime=market_regime(as_of=latest,series=series)
    except HTTPException: regime={"regime":"NOT_EVALUABLE"}
    market_score={"RISK_ON":100.0,"MIXED":50.0,"RISK_OFF":0.0}.get(regime.get("regime"))
    sector_score_by_symbol = {}
    sector_data_status = "NOT_EVALUABLE"
    try:
        sector_report = sector_rotation_from_constituents(as_of=latest)
        sector_scores = {row["index_code"]: row.get("sector_score") for row in sector_report.get("sectors", [])}
        from sqlalchemy import MetaData, Table, select, func, and_
        meta = MetaData()
        memberships = Table("nse_universe_index_memberships", meta, autoload_with=engine)
        catalog = Table("nse_universe_indices", meta, autoload_with=engine)
        latest_memberships = select(
            memberships.c.index_code,
            func.max(memberships.c.snapshot_date).label("snapshot_date"),
        ).where(memberships.c.snapshot_date <= latest).group_by(memberships.c.index_code).subquery()
        with engine.connect() as conn:
            member_rows = conn.execute(select(
                memberships.c.symbol, memberships.c.index_code
            ).join(latest_memberships, and_(
                latest_memberships.c.index_code == memberships.c.index_code,
                latest_memberships.c.snapshot_date == memberships.c.snapshot_date,
            )).join(catalog, catalog.c.index_code == memberships.c.index_code).where(
                catalog.c.index_category == "SectoralIndices",
                memberships.c.series == series.upper(),
            )).mappings().all()
        for member in member_rows:
            score = sector_scores.get(member["index_code"])
            if score is not None:
                sector_score_by_symbol[member["symbol"]] = max(
                    sector_score_by_symbol.get(member["symbol"], 0.0), float(score)
                )
        sector_data_status = "AVAILABLE" if sector_score_by_symbol else "NO_MAPPED_SECTOR_SCORES"
    except (HTTPException, SQLAlchemyError, KeyError, TypeError, ValueError):
        sector_data_status = "NOT_EVALUABLE"
    from app.fundamentals.can_slim import evaluate_can_slim
    results=[]
    for snap in snaps:
        symbol=snap["symbol"]; close=float(snap["close"])
        avg_vol=float(snap["avg_volume_20"]) if snap["avg_volume_20"] is not None else None
        turnover=avg_vol*close if avg_vol is not None else None
        min_sig=signal_map["MINERVINI"].get(symbol,{}).get("status")
        rs_sig=signal_map["TRADERLION_RS"].get(symbol,{}).get("status")
        vcp_sig=signal_map["VCP"].get(symbol,{}).get("status")
        min_score=100.0 if min_sig=="PASS" else (0.0 if min_sig=="FAIL" else None)
        rs_score=float(snap["rs_percentile"]) if snap["rs_percentile"] is not None else (100.0 if rs_sig=="PASS" else None)
        fdata=fundamentals_map.get(symbol)
        can_score=evaluate_can_slim({**fdata,"rs_percentile":snap["rs_percentile"]}).get("score") if fdata else None
        vcp_score=100.0 if vcp_sig=="BREAKOUT" else (70.0 if vcp_sig=="SETUP" else (0.0 if vcp_sig=="NO_SETUP" else None))
        vr=float(snap["volume_ratio_20"]) if snap["volume_ratio_20"] is not None else None
        dist=float(snap["pct_from_52w_high"]) if snap["pct_from_52w_high"] is not None else None
        pv_score=(0.6*min(100.0,max(0.0,vr*50))+0.4*min(100.0,max(0.0,100+4*dist))) if vr is not None and dist is not None else None
        components={"market_condition":market_score,"sector_strength":sector_score_by_symbol.get(symbol),"minervini_trend_template":min_score,
            "relative_strength":rs_score,"can_slim_fundamentals":can_score,"price_volume":pv_score,
            "vcp_base_quality":vcp_score,"risk_reward":None}
        scored=score_candidate(components=components,avg_turnover_inr=turnover,min_turnover_inr=min_turnover_inr)
        if include_rejected or scored["status"]!="REJECTED":
            results.append({"symbol":symbol,"close":close,"minervini_status":min_sig,"rs_status":rs_sig,"vcp_status":vcp_sig,**scored})
    results.sort(key=lambda x:(x["score"] is not None,x["score"] or -1),reverse=True)
    return {"as_of":latest.isoformat(),"series":series.upper(),"market_regime":regime.get("regime"),
        "count":min(limit,len(results)),"total_candidates":len(results),"candidates":results[:limit],
        "notes":[f"Sector-strength mapping status: {sector_data_status}; mapped symbols use the best available sector score across their NSE sector-index memberships.",
        "Liquidity uses avg_volume_20 × latest close as a turnover proxy, not true average traded value.",
        "Risk/reward is unknown until a stop and target are supplied; missing components are renormalized.",
        "Fundamentals are included only when reported_date is on or before the screen date."]}


@router.get("/api/v1/brokers/profiles", tags=["broker-costs"])
def broker_cost_profiles():
    from app.brokers.charges import broker_profiles
    return {"profiles": broker_profiles(), "execution_mode": "MANUAL_ONLY"}


@router.post("/api/v1/brokers/estimate-costs", tags=["broker-costs"])
def estimate_broker_costs(payload: dict):
    from app.brokers.charges import estimate_nse_equity_charges
    try:
        return estimate_nse_equity_charges(
            broker=payload.get("broker", "ZERODHA"),
            buy_value=payload["buy_value_inr"], sell_value=payload["sell_value_inr"],
            product=payload.get("product", "DELIVERY"),
            dp_charge=payload.get("dp_charge_inr", 0.0),
            exchange_rate_pct=payload.get("exchange_rate_pct", 0.00307),
            include_ipft=payload.get("include_ipft", True),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/v1/portfolio/trades", tags=["portfolio"])
def open_paper_trade(payload: dict):
    """Record a manually executed long cash-equity trade; never sends an order."""
    from datetime import datetime, timezone
    from sqlalchemy import insert
    from app.portfolio.journal import paper_trades, validate_open_trade
    try:
        values = validate_open_trade(payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    values.update(status="OPEN", created_at=now, updated_at=now)
    with _market_engine().begin() as conn:
        result = conn.execute(insert(paper_trades).values(**values))
        trade_id = result.inserted_primary_key[0]
    return {"trade_id": trade_id, "status": "OPEN", "execution_mode": "MANUAL_ONLY",
            "message": "Journal entry recorded. No broker order was placed."}


@router.post("/api/v1/portfolio/trades/{trade_id}/close", tags=["portfolio"])
def close_paper_trade(trade_id: int, payload: dict):
    """Close a journal entry using the operator-supplied actual fill price/date."""
    from datetime import datetime, timezone
    from sqlalchemy import select, update
    from app.portfolio.journal import paper_trades
    try:
        exit_price = float(payload["exit_price"])
        exit_date = date.fromisoformat(str(payload["exit_date"]))
        if exit_price <= 0:
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(400, "A positive exit_price and exit_date (YYYY-MM-DD) are required") from exc
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with _market_engine().begin() as conn:
        row = conn.execute(select(paper_trades).where(paper_trades.c.id == trade_id).with_for_update()).mappings().first()
        if row is None:
            raise HTTPException(404, "Paper trade not found")
        if row["status"] != "OPEN":
            raise HTTPException(409, "Paper trade is already closed")
        if exit_date < row["entry_date"]:
            raise HTTPException(400, "exit_date cannot precede entry_date")
        pnl = (exit_price - float(row["entry_price"])) * int(row["quantity"])
        conn.execute(update(paper_trades).where(paper_trades.c.id == trade_id).values(
            status="CLOSED", exit_date=exit_date, exit_price=exit_price, updated_at=now))
    return {"trade_id": trade_id, "status": "CLOSED", "realized_pnl_inr": round(pnl, 2),
            "execution_mode": "MANUAL_ONLY", "message": "Journal entry closed. No broker order was placed."}


@router.get("/api/v1/portfolio", tags=["portfolio"])
def portfolio_summary():
    """Return open journal positions, latest SQL marks and realized/unrealized accounting."""
    from sqlalchemy import select, func
    from app.portfolio.journal import paper_trades, serialize_trade
    from app.data.bhavcopy import daily_ohlcv
    with _market_engine().connect() as conn:
        rows = conn.execute(select(paper_trades).order_by(paper_trades.c.entry_date, paper_trades.c.id)).mappings().all()
        open_rows = [r for r in rows if r["status"] == "OPEN"]
        closed_rows = [r for r in rows if r["status"] == "CLOSED"]
        output = []
        for row in rows:
            mark = None
            if row["status"] == "OPEN":
                mark = conn.execute(select(daily_ohlcv.c.close).where(
                    daily_ohlcv.c.symbol == row["symbol"], daily_ohlcv.c.series == "EQ"
                ).order_by(daily_ohlcv.c.trade_date.desc()).limit(1)).scalar_one_or_none()
                mark = float(mark) if mark is not None else None
            output.append(serialize_trade(row, mark))
    open_risk = sum(max(0.0, float(r["entry_price"])-float(r["initial_stop"]))*int(r["quantity"]) for r in open_rows)
    exposure = sum(float(r["entry_price"])*int(r["quantity"]) for r in open_rows)
    unrealized = sum((float(x.get("mark_price", x["entry_price"]))-float(x["entry_price"]))*int(x["quantity"])
                     for x in output if x["status"] == "OPEN" and x.get("mark_price") is not None)
    realized = sum((float(r["exit_price"])-float(r["entry_price"]))*int(r["quantity"]) for r in closed_rows)
    return {"execution_mode": "MANUAL_ONLY", "open_positions": len(open_rows),
            "closed_trades": len(closed_rows), "open_risk_inr": round(open_risk, 2),
            "entry_cost_exposure_inr": round(exposure, 2), "unrealized_pnl_inr": round(unrealized, 2),
            "realized_pnl_inr": round(realized, 2), "trades": output,
            "note": "Open P&L uses latest available EQ close, which may be stale. Journal entries represent manually executed trades."}


@router.get("/api/v1/data/quality", tags=["data-quality"])
def data_quality(series: str = "EQ", as_of: date | None = None):
    """Portable SQL data checks; no source files or external network are accessed."""
    from sqlalchemy import select, func, and_, or_
    from app.data.bhavcopy import daily_ohlcv
    table = daily_ohlcv
    filters = [table.c.series == series.upper()]
    if as_of:
        filters.append(table.c.trade_date <= as_of)
    with _market_engine().connect() as conn:
        first_day, last_day, dates, symbols, total = conn.execute(select(
            func.min(table.c.trade_date), func.max(table.c.trade_date),
            func.count(func.distinct(table.c.trade_date)), func.count(func.distinct(table.c.symbol)),
            func.count()
        ).where(*filters)).one()
        invalid = conn.execute(select(func.count()).select_from(table).where(*filters, or_(
            table.c.open <= 0, table.c.high <= 0, table.c.low <= 0, table.c.close <= 0,
            table.c.volume < 0, or_(table.c.low > table.c.open, table.c.low > table.c.close),
            or_(table.c.high < table.c.open, table.c.high < table.c.close), table.c.low > table.c.high
        ))).scalar_one()
        daily = conn.execute(select(table.c.trade_date, func.count().label("bars")).where(*filters)
                             .group_by(table.c.trade_date).order_by(table.c.trade_date)).all()
        latest_rows = daily[-1][1] if daily else 0
        previous_rows = daily[-2][1] if len(daily) > 1 else None
    jump = (latest_rows - previous_rows) if previous_rows is not None else None
    return {"series": series.upper(), "as_of": last_day.isoformat() if last_day else None,
            "first_date": first_day.isoformat() if first_day else None, "trading_dates": int(dates or 0),
            "unique_symbols": int(symbols or 0), "total_bars": int(total or 0),
            "latest_session_bars": int(latest_rows or 0), "previous_session_bars": int(previous_rows) if previous_rows is not None else None,
            "latest_session_count_change": int(jump) if jump is not None else None,
            "invalid_ohlcv_rows": int(invalid or 0),
            "status": "NO_DATA" if not total else ("INVALID_ROWS" if invalid else "BASIC_CHECKS_PASSED"),
            "limitations": ["This checks stored row invariants, not completeness against the official exchange universe.",
                            "Calendar gaps, symbol suspensions, corporate actions and listing history need official reference data."]}


@router.get("/api/v1/market/sector-rotation/constituents", tags=["market-context"])
def sector_rotation_from_constituents(as_of: date | None = None):
    """Compute sector breadth/rotation from the latest stored NSE sectoral-index members."""
    from sqlalchemy import MetaData, Table, select, func, desc, and_
    from app.data.bhavcopy import daily_ohlcv
    from app.indicators.engine import indicator_snapshots, index_ohlcv
    from app.market.sector_rotation import rank_sector_constituents
    benchmark_code = _benchmark_index_code()

    engine = _market_engine()
    meta = MetaData()
    memberships = Table("nse_universe_index_memberships", meta, autoload_with=engine)
    catalog = Table("nse_universe_indices", meta, autoload_with=engine)
    cutoff = as_of or date.today()
    with engine.connect() as conn:
        latest_per_index = select(
            memberships.c.index_code,
            func.max(memberships.c.snapshot_date).label("snapshot_date"),
        ).where(memberships.c.snapshot_date <= cutoff).group_by(memberships.c.index_code).subquery()
        snapshot_date = conn.execute(select(func.max(latest_per_index.c.snapshot_date))).scalar_one_or_none()
        if snapshot_date is None:
            raise HTTPException(404, "No NSE index constituent snapshots found. Run app.data.nse_universe_sync first.")
        member_stmt = select(
            memberships.c.snapshot_date, memberships.c.index_code, memberships.c.symbol,
            memberships.c.sector_name, catalog.c.index_name,
        ).join(latest_per_index, and_(
            latest_per_index.c.index_code == memberships.c.index_code,
            latest_per_index.c.snapshot_date == memberships.c.snapshot_date,
        )).join(catalog, catalog.c.index_code == memberships.c.index_code).where(
            catalog.c.index_category == "SectoralIndices",
            memberships.c.series == "EQ",
        )
        members = [dict(r) for r in conn.execute(member_stmt).mappings().all()]
        if not members:
            raise HTTPException(404, "No sectoral-index constituent rows in the latest NSE universe snapshot")
        symbols = sorted({m["symbol"] for m in members})
        market_date = conn.execute(select(func.max(daily_ohlcv.c.trade_date)).where(
            daily_ohlcv.c.series == "EQ", daily_ohlcv.c.trade_date <= cutoff
        )).scalar_one_or_none()
        if market_date is None:
            raise HTTPException(404, "No EQ daily OHLCV history available")
        trading_dates = conn.execute(select(daily_ohlcv.c.trade_date).distinct().where(
            daily_ohlcv.c.series == "EQ", daily_ohlcv.c.trade_date <= market_date
        ).order_by(desc(daily_ohlcv.c.trade_date)).limit(253)).scalars().all()
        start_date = min(trading_dates) if trading_dates else market_date
        stmt = select(
            daily_ohlcv.c.trade_date, daily_ohlcv.c.symbol, daily_ohlcv.c.close,
            indicator_snapshots.c.sma_50, indicator_snapshots.c.sma_200,
        ).select_from(daily_ohlcv.outerjoin(indicator_snapshots, and_(
            indicator_snapshots.c.trade_date == daily_ohlcv.c.trade_date,
            indicator_snapshots.c.symbol == daily_ohlcv.c.symbol,
            indicator_snapshots.c.series == daily_ohlcv.c.series,
        ))).where(
            daily_ohlcv.c.symbol.in_(symbols), daily_ohlcv.c.series == "EQ",
            daily_ohlcv.c.trade_date >= start_date, daily_ohlcv.c.trade_date <= market_date,
        ).order_by(daily_ohlcv.c.symbol, daily_ohlcv.c.trade_date)
        rows = conn.execute(stmt).mappings().all()
        benchmark = conn.execute(select(index_ohlcv.c.trade_date, index_ohlcv.c.close).where(
            index_ohlcv.c.index_code == benchmark_code, index_ohlcv.c.trade_date <= market_date
        ).order_by(index_ohlcv.c.trade_date)).mappings().all()
        # Resolve NSE sector index names to locally imported official index histories.
        from app.data.benchmark_data import market_indices
        index_meta = conn.execute(select(market_indices.c.index_code, market_indices.c.index_name)).all()
        def _name_key(value):
            import re
            return re.sub(r"[^A-Z0-9]", "", str(value or "").upper().replace("NIFTY", ""))
        name_to_code = {_name_key(name): code for code, name in index_meta}
        sector_codes = {m["index_code"]: name_to_code.get(_name_key(m.get("index_name") or m.get("sector_name")))
                        for m in members}
        sector_codes = {k: v for k, v in sector_codes.items() if v}
        sector_index_rows = []
        if sector_codes:
            sector_index_rows = conn.execute(select(
                index_ohlcv.c.trade_date, index_ohlcv.c.index_code, index_ohlcv.c.close
            ).where(index_ohlcv.c.index_code.in_(sorted(set(sector_codes.values()))),
                    index_ohlcv.c.trade_date <= market_date)
             .order_by(index_ohlcv.c.index_code, index_ohlcv.c.trade_date)).mappings().all()

    histories = {}
    for row in rows:
        histories.setdefault(row["symbol"], []).append(dict(row))
    benchmark_returns = {}
    benchmark_closes = [float(x["close"]) for x in benchmark]
    for period in (63, 126, 252):
        if len(benchmark_closes) > period and benchmark_closes[-period-1] > 0:
            benchmark_returns[period] = (benchmark_closes[-1] / benchmark_closes[-period-1] - 1) * 100
    sector_index_histories = {}
    code_to_sector = {v: k for k, v in sector_codes.items()}
    for row in sector_index_rows:
        sector_code = code_to_sector.get(row["index_code"])
        if sector_code:
            sector_index_histories.setdefault(sector_code, []).append(dict(row))
    results = rank_sector_constituents(
        members, histories, as_of=market_date, benchmark_returns=benchmark_returns,
        sector_index_histories=sector_index_histories, benchmark_history=[dict(x) for x in benchmark],
    )
    return {
        "as_of": market_date.isoformat(),
        "constituent_snapshot_date": snapshot_date.isoformat(),
        "universe": "NSE sectoral index EQ constituents",
        "methodology": {
            "primary_price_signal": "Official NSE sector-index OHLCV when imported; index methodology determines constituent weights",
            "fallback_price_signal": "Equal-weighted constituent return proxy when official sector-index history is unavailable",
            "relative_strength": f"{benchmark_code}-relative, four non-overlapping 63-session periods weighted 40/20/20/20",
            "sector_score": "80% cross-sector relative-strength percentile + 20% constituent breadth confirmation",
            "breadth": "Percentage of constituents above 50DMA and 200DMA",
            "rotation_map": "RRG-style RS-Ratio and RS-Momentum approximation; not proprietary JdK coefficients",
        },
        "benchmark_available": bool(benchmark_returns),
        "official_sector_index_histories_available": len(sector_index_histories),
        "sectors": results,
    }


@router.post("/api/v1/universe/nse-index-constituents/sync", tags=["universe"])
def sync_nse_index_constituents(payload: dict | None = None):
    """Fetch and persist current NSE broad-market and sectoral index memberships via nselib."""
    from app.data.nse_universe_sync import sync_nse_universe
    payload = payload or {}
    categories = payload.get("categories") or ["SectoralIndices", "BroadMarketIndices"]
    allowed = {"SectoralIndices", "BroadMarketIndices", "ThematicIndices", "StrategyIndices"}
    if not isinstance(categories, list) or not categories or set(categories) - allowed:
        raise HTTPException(400, "categories must be a non-empty list of supported nselib index categories")
    try:
        return sync_nse_universe(categories=categories)
    except Exception as exc:
        raise HTTPException(502, f"NSE constituent sync failed: {exc}") from exc


@router.get("/api/v1/universe/nse-index-constituents", tags=["universe"])
def nse_index_constituents(index_category: str | None = None, symbol: str | None = None,
                           snapshot_date: date | None = None, limit: int = 5000):
    from sqlalchemy import MetaData, Table, select, func, desc, and_
    if limit < 1 or limit > 20000:
        raise HTTPException(400, "limit must be between 1 and 20000")
    engine = _market_engine()
    meta = MetaData()
    memberships = Table("nse_universe_index_memberships", meta, autoload_with=engine)
    catalog = Table("nse_universe_indices", meta, autoload_with=engine)
    with engine.connect() as conn:
        if snapshot_date is None:
            latest_per_index = select(
                memberships.c.index_code,
                func.max(memberships.c.snapshot_date).label("snapshot_date"),
            ).group_by(memberships.c.index_code).subquery()
            stmt = select(memberships, catalog.c.index_name, catalog.c.index_category).join(
                latest_per_index, and_(
                    latest_per_index.c.index_code == memberships.c.index_code,
                    latest_per_index.c.snapshot_date == memberships.c.snapshot_date,
                )
            ).join(catalog, catalog.c.index_code == memberships.c.index_code)
            snap = conn.execute(select(func.max(latest_per_index.c.snapshot_date))).scalar_one_or_none()
        else:
            snap = snapshot_date
            stmt = select(memberships, catalog.c.index_name, catalog.c.index_category).join(
                catalog, catalog.c.index_code == memberships.c.index_code
            ).where(memberships.c.snapshot_date == snap)
        if snap is None:
            return {"snapshot_date": None, "count": 0, "memberships": []}
        if index_category:
            stmt = stmt.where(catalog.c.index_category == index_category)
        if symbol:
            stmt = stmt.where(memberships.c.symbol == symbol.upper())
        stmt = stmt.order_by(catalog.c.index_category, catalog.c.index_name, memberships.c.symbol).limit(limit)
        records = [dict(r) for r in conn.execute(stmt).mappings().all()]
    for row in records:
        for key, value in list(row.items()):
            if hasattr(value, "isoformat"):
                row[key] = value.isoformat()
    return {"snapshot_date": snap.isoformat(), "count": len(records), "memberships": records}


@router.get("/api/v1/universe/nse-equities", tags=["universe"])
def nse_equity_universe(snapshot_date: date | None = None, traded_within_days: int | None = 45,
                        limit: int = 5000):
    """Return the latest stored NSE EQ universe, optionally requiring recent OHLCV activity."""
    from datetime import timedelta
    from sqlalchemy import MetaData, Table, select, func, desc
    from app.data.bhavcopy import daily_ohlcv
    if limit < 1 or limit > 20000:
        raise HTTPException(400, "limit must be between 1 and 20000")
    if traded_within_days is not None and not 1 <= traded_within_days <= 365:
        raise HTTPException(400, "traded_within_days must be between 1 and 365, or null")
    engine = _market_engine()
    meta = MetaData()
    universe = Table("nse_universe_symbols", meta, autoload_with=engine)
    with engine.connect() as conn:
        snap = snapshot_date or conn.execute(select(func.max(universe.c.snapshot_date))).scalar_one_or_none()
        if snap is None:
            return {"snapshot_date": None, "count": 0, "symbols": []}
        stmt = select(universe).where(universe.c.snapshot_date == snap, universe.c.series == "EQ")
        if traded_within_days is not None:
            latest_market_date = conn.execute(select(func.max(daily_ohlcv.c.trade_date)).where(
                daily_ohlcv.c.series == "EQ")).scalar_one_or_none()
            if latest_market_date is None:
                return {"snapshot_date": snap.isoformat(), "count": 0, "symbols": [],
                        "warning": "No EQ OHLCV data available to apply recent-trading filter"}
            threshold = latest_market_date - timedelta(days=traded_within_days)
            active_symbols = select(daily_ohlcv.c.symbol).where(
                daily_ohlcv.c.series == "EQ", daily_ohlcv.c.trade_date >= threshold,
                daily_ohlcv.c.trade_date <= latest_market_date,
            ).distinct()
            stmt = stmt.where(universe.c.symbol.in_(active_symbols))
        stmt = stmt.order_by(universe.c.symbol).limit(limit)
        records = [dict(r) for r in conn.execute(stmt).mappings().all()]
    for row in records:
        for key, value in list(row.items()):
            if hasattr(value, "isoformat"):
                row[key] = value.isoformat()
    return {"snapshot_date": snap.isoformat(), "traded_within_days": traded_within_days,
            "count": len(records), "symbols": records}



@router.get("/api/v1/market/rs-blue-dots", tags=["market-context"])
def rs_blue_dots(as_of: date | None = None, active_sessions: int = 10,
                 lookback_sessions: int = 252, limit: int = 100,
                 offset: int = 0, include_inactive: bool = False):
    """Find early RS-line leaders, using only the current stored EQ indicator universe."""
    from sqlalchemy import select, func
    from app.data.bhavcopy import daily_ohlcv
    from app.indicators.engine import index_ohlcv, indicator_snapshots
    from app.market.rs_blue_dot import calculate_blue_dots

    if active_sessions < 1 or active_sessions > lookback_sessions:
        raise HTTPException(400, "active_sessions must be between 1 and lookback_sessions")
    if lookback_sessions < 2 or lookback_sessions > 504:
        raise HTTPException(400, "lookback_sessions must be between 2 and 504")
    if limit < 1 or limit > 1000 or offset < 0 or offset > 100000:
        raise HTTPException(400, "limit must be 1..1000 and offset must be 0..100000")

    benchmark_code = _benchmark_index_code()
    with _market_engine().connect() as conn:
        latest_stock_date = conn.execute(select(func.max(daily_ohlcv.c.trade_date)).where(
            daily_ohlcv.c.series == "EQ",
            daily_ohlcv.c.trade_date <= as_of if as_of else True,
        )).scalar_one_or_none()
        if latest_stock_date is None:
            raise HTTPException(404, "No EQ OHLCV history available for Blue Dot analysis")

        latest_benchmark_date = conn.execute(select(func.max(index_ohlcv.c.trade_date)).where(
            index_ohlcv.c.index_code == benchmark_code,
            index_ohlcv.c.trade_date <= latest_stock_date,
        )).scalar_one_or_none()
        if latest_benchmark_date is None:
            raise HTTPException(422, f"No {benchmark_code} history available on or before {latest_stock_date}")

        # Use the latest indicator universe no later than the actual benchmark
        # session so a later snapshot cannot leak future symbols into this run.
        latest_indicator_date = conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(
            indicator_snapshots.c.series == "EQ",
            indicator_snapshots.c.trade_date <= latest_benchmark_date,
        )).scalar_one_or_none()
        if latest_indicator_date is None:
            raise HTTPException(404, "No EQ indicator universe available on or before the benchmark date")

        universe_symbols = conn.execute(select(indicator_snapshots.c.symbol).where(
            indicator_snapshots.c.series == "EQ",
            indicator_snapshots.c.trade_date == latest_indicator_date,
        )).scalars().all()

        required_sessions = lookback_sessions + active_sessions - 1
        benchmark_rows = conn.execute(
            select(index_ohlcv.c.trade_date, index_ohlcv.c.close).where(
                index_ohlcv.c.index_code == benchmark_code,
                index_ohlcv.c.trade_date <= latest_benchmark_date,
            ).order_by(index_ohlcv.c.trade_date.desc()).limit(required_sessions)
        ).mappings().all()
        benchmark_rows = list(reversed([dict(row) for row in benchmark_rows]))
        if len(benchmark_rows) < required_sessions:
            raise HTTPException(422, f"Insufficient {benchmark_code} history: {len(benchmark_rows)} matched sessions; {required_sessions} required")

        latest = benchmark_rows[-1]["trade_date"]
        first_date = benchmark_rows[0]["trade_date"]
        stock_rows = conn.execute(
            select(daily_ohlcv.c.trade_date, daily_ohlcv.c.symbol, daily_ohlcv.c.close).where(
                daily_ohlcv.c.series == "EQ",
                daily_ohlcv.c.symbol.in_(universe_symbols),
                daily_ohlcv.c.trade_date >= first_date,
                daily_ohlcv.c.trade_date <= latest,
            ).order_by(daily_ohlcv.c.symbol, daily_ohlcv.c.trade_date)
        ).mappings().all()

    results = calculate_blue_dots(
        stock_rows, benchmark_rows, as_of=latest,
        lookback_sessions=lookback_sessions, active_sessions=active_sessions,
    )
    # Symbols with no stock candles in the requested benchmark window must
    # remain visible as NOT_EVALUABLE instead of silently disappearing.
    result_symbols = {row["symbol"] for row in results}
    for symbol in universe_symbols:
        if symbol not in result_symbols:
            results.append({
                "symbol": symbol, "status": "NOT_EVALUABLE",
                "reason": "NO_MATCHED_STOCK_BENCHMARK_SESSIONS",
                "matched_sessions": 0, "required_sessions": required_sessions,
                "as_of": None, "rs_line": None, "price_close": None,
                "price_lookback_high": None,
                "data_note": "No stock candles matched the benchmark sessions in the requested window.",
            })
    benchmark_dates = {row["trade_date"] for row in benchmark_rows}
    raw_stock_counts = {}
    matched_counts = {}
    for row in stock_rows:
        symbol = str(row["symbol"])
        raw_stock_counts[symbol] = raw_stock_counts.get(symbol, 0) + 1
        if row["trade_date"] in benchmark_dates and row["close"] is not None and float(row["close"]) > 0:
            matched_counts[symbol] = matched_counts.get(symbol, 0) + 1
    matched_values = sorted(matched_counts.get(symbol, 0) for symbol in universe_symbols)
    matched_summary = {
        "symbols_in_indicator_universe": len(universe_symbols),
        "symbols_with_stock_rows": sum(1 for symbol in universe_symbols if raw_stock_counts.get(symbol, 0) > 0),
        "symbols_with_any_matched_sessions": sum(1 for value in matched_values if value > 0),
        "symbols_with_zero_matched_sessions": sum(1 for value in matched_values if value == 0),
        "symbols_with_required_sessions": sum(1 for value in matched_values if value >= required_sessions),
        "min_matched_sessions": matched_values[0] if matched_values else 0,
        "median_matched_sessions": matched_values[len(matched_values) // 2] if matched_values else 0,
        "max_matched_sessions": matched_values[-1] if matched_values else 0,
        "sample_symbols": [
            {"symbol": symbol, "stock_rows": raw_stock_counts.get(symbol, 0),
             "matched_sessions": matched_counts.get(symbol, 0)}
            for symbol in list(raw_stock_counts)[:10]
        ],
    }
    status_counts = {
        status: sum(1 for row in results if row["status"] == status)
        for status in ("BLUE_DOT", "INACTIVE", "NOT_EVALUABLE")
    }
    visible = results if include_inactive else [row for row in results if row["status"] == "BLUE_DOT"]
    return {
        "as_of": latest.isoformat(),
        "benchmark": benchmark_code,
        "universe": "symbols with EQ indicator snapshots on the latest available indicator date",
        "indicator_universe_date": latest_indicator_date.isoformat(),
        "indicator_universe_count": len(universe_symbols),
        "lookback_sessions": lookback_sessions,
        "active_sessions": active_sessions,
        "counts": status_counts,
        "count": len(visible),
        "total": len(visible),
        "limit": limit,
        "offset": offset,
        "signals": visible[offset:offset + limit],
        "execution_mode": "MANUAL_ONLY",
        "methodology": {
            "definition": "RS line (stock close / benchmark close) makes a strict new rolling lookback-session high within the active window while stock price remains below its own rolling lookback-session high.",
            "rs_line": "Matched daily stock close divided by matched NIFTY benchmark close; distinct from RS percentile.",
            "active_window": f"Latest {active_sessions} matched sessions, including the latest session.",
            "price_condition": "Latest close is below the highest close in the latest lookback window.",
        },
        "data_quality": {
            "benchmark_sessions": len(benchmark_rows),
            "required_benchmark_sessions": required_sessions,
            "stock_rows_loaded": len(stock_rows),
            "matched_session_coverage": matched_summary,
            "not_evaluable_count": status_counts["NOT_EVALUABLE"],
            "universe_note": "The calculation covers the latest indicator-snapshot universe, not every NSE listing. Suspended, newly listed or sparse-history symbols may be NOT_EVALUABLE.",
        },
        "note": "Research signal only. No order is placed; execution remains manual.",
    }


@router.get("/api/v1/screener/diagnostics", tags=["dashboard", "data-quality"])
def screener_diagnostics(as_of: date | None = None, series: str = "EQ"):
    """Explain screener universe, data coverage and liquidity-gate sensitivity."""
    from sqlalchemy import select, func
    from app.indicators.engine import indicator_snapshots

    with _market_engine().connect() as conn:
        latest = conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(
            indicator_snapshots.c.series == series.upper(),
            indicator_snapshots.c.trade_date <= as_of if as_of else True,
        )).scalar_one_or_none()
        if latest is None:
            raise HTTPException(404, "No indicator snapshots available")
        rows = conn.execute(select(
            indicator_snapshots.c.symbol,
            indicator_snapshots.c.close,
            indicator_snapshots.c.avg_volume_20,
        ).where(
            indicator_snapshots.c.series == series.upper(),
            indicator_snapshots.c.trade_date == latest,
        )).mappings().all()

    thresholds = [500_000, 1_000_000, 2_000_000, 5_000_000, 10_000_000,
                  20_000_000, 50_000_000]
    counts = {str(value): 0 for value in thresholds}
    missing_turnover = 0
    evaluated = 0
    for row in rows:
        close = float(row["close"]) if row["close"] is not None else None
        volume = float(row["avg_volume_20"]) if row["avg_volume_20"] is not None else None
        turnover = close * volume if close is not None and volume is not None else None
        if turnover is None:
            missing_turnover += 1
            continue
        evaluated += 1
        for threshold in thresholds:
            if turnover >= threshold:
                counts[str(threshold)] += 1

    return {
        "as_of": latest.isoformat(),
        "series": series.upper(),
        "indicator_universe_count": len(rows),
        "liquidity_evaluable_count": evaluated,
        "liquidity_unknown_count": missing_turnover,
        "turnover_proxy": "avg_volume_20 * latest close; not true average traded value",
        "liquidity_threshold_sensitivity_inr": [
            {"minimum_turnover_inr": threshold, "eligible_count": counts[str(threshold)],
             "rejected_count": evaluated - counts[str(threshold)]}
            for threshold in thresholds
        ],
        "important_limitations": [
            "Universe is the set of symbols with indicator snapshots on the selected date, not necessarily every current NSE EQ listing.",
            "This diagnostic does not count symbols excluded before indicator generation.",
            "The existing screener's default minimum turnover is INR 20,000,000 (INR 2 crore).",
            "The screener API limit and frontend display limit can further reduce visible rows.",
        ],
    }



@router.get("/api/v1/market/multi-strategy-shortlist", tags=["dashboard", "strategies"])
def multi_strategy_shortlist(as_of: date | None = None, series: str = "EQ",
                             min_confirmations: int = 1, limit: int = 100):
    """Cross-strategy shortlist with raw statuses and transparent confluence tiers."""
    from sqlalchemy import select, func
    from app.indicators.engine import indicator_snapshots
    from app.strategies.engine import strategy_signals

    if min_confirmations < 1 or min_confirmations > 4:
        raise HTTPException(400, "min_confirmations must be between 1 and 4")
    if limit < 1 or limit > 500:
        raise HTTPException(400, "limit must be between 1 and 500")

    strategy_codes = {
        "minervini": "MINERVINI_TREND_TEMPLATE",
        "weinstein": "WEINSTEIN_STAGE_ANALYSIS",
        "traderlion_rs": "TRADERLION_RS_LEADERSHIP",
        "vcp": "VCP_BREAKOUT",
    }
    with _market_engine().connect() as conn:
        latest = conn.execute(select(func.max(indicator_snapshots.c.trade_date)).where(
            indicator_snapshots.c.series == series.upper(),
            indicator_snapshots.c.trade_date <= as_of if as_of else True,
        )).scalar_one_or_none()
        if latest is None:
            raise HTTPException(404, "No indicator snapshots available")
        snapshots = conn.execute(select(
            indicator_snapshots.c.symbol, indicator_snapshots.c.close,
            indicator_snapshots.c.rs_percentile, indicator_snapshots.c.pct_from_52w_high,
        ).where(
            indicator_snapshots.c.series == series.upper(),
            indicator_snapshots.c.trade_date == latest,
        )).mappings().all()
        signals = conn.execute(select(
            strategy_signals.c.symbol, strategy_signals.c.strategy_code,
            strategy_signals.c.status, strategy_signals.c.stage,
            strategy_signals.c.score, strategy_signals.c.explanation,
            strategy_signals.c.conditions_json,
        ).where(
            strategy_signals.c.series == series.upper(),
            strategy_signals.c.signal_date == latest,
            strategy_signals.c.strategy_code.in_(list(strategy_codes.values())),
        )).mappings().all()

    by_symbol = {}
    for row in signals:
        name = next((key for key, code in strategy_codes.items() if code == row["strategy_code"]), None)
        if name:
            by_symbol.setdefault(row["symbol"], {})[name] = {
                "status": row["status"], "stage": row["stage"],
                "score": float(row["score"]) if row["score"] is not None else None,
                "explanation": row["explanation"], "conditions": row["conditions_json"],
            }

    candidates = []
    for snap in snapshots:
        symbol = snap["symbol"]
        raw = by_symbol.get(symbol, {})
        statuses = {name: raw.get(name, {}).get("status", "UNKNOWN") for name in strategy_codes}
        confirmations = []
        if statuses["minervini"] == "PASS":
            confirmations.append("MINERVINI")
        if statuses["weinstein"] == "STAGE_2":
            confirmations.append("WEINSTEIN_STAGE_2")
        if statuses["traderlion_rs"] == "PASS":
            confirmations.append("TRADERLION_RS")
        if statuses["vcp"] in {"SETUP", "BREAKOUT"}:
            confirmations.append("VCP_" + statuses["vcp"])

        count = len(confirmations)
        if count >= 3 and "MINERVINI" in confirmations and "WEINSTEIN_STAGE_2" in confirmations:
            tier = "TIER_1_STRONG_CONFLUENCE"
        elif count >= 2:
            tier = "TIER_2_DEVELOPING_LEADER"
        elif count == 1:
            tier = "TIER_3_WATCHLIST"
        else:
            tier = "NO_CONFLUENCE"

        if count >= min_confirmations:
            candidates.append({
                "symbol": symbol, "close": float(snap["close"]),
                "rs_percentile": float(snap["rs_percentile"]) if snap["rs_percentile"] is not None else None,
                "pct_from_52w_high": float(snap["pct_from_52w_high"]) if snap["pct_from_52w_high"] is not None else None,
                "confluence_count": count, "confluence": confirmations,
                "tier": tier, "strategies": {name: raw.get(name, {
                    "status": "UNKNOWN", "stage": None, "score": None,
                    "explanation": "No signal row for this symbol/date.", "conditions": [],
                }) for name in strategy_codes},
            })

    tier_order = {"TIER_1_STRONG_CONFLUENCE": 0, "TIER_2_DEVELOPING_LEADER": 1,
                  "TIER_3_WATCHLIST": 2, "NO_CONFLUENCE": 3}
    candidates.sort(key=lambda row: (tier_order[row["tier"]], -row["confluence_count"],
                                     -(row["rs_percentile"] if row["rs_percentile"] is not None else -1)))
    return {
        "as_of": latest.isoformat(), "series": series.upper(),
        "count": min(limit, len(candidates)), "total_candidates": len(candidates),
        "min_confirmations": min_confirmations, "candidates": candidates[:limit],
        "tier_rules": {
            "TIER_1_STRONG_CONFLUENCE": "At least 3 confirmations including Minervini PASS and Weinstein STAGE_2.",
            "TIER_2_DEVELOPING_LEADER": "At least 2 confirmations.",
            "TIER_3_WATCHLIST": "Exactly 1 confirmation.",
            "NO_CONFLUENCE": "No qualifying confirmations (not returned with default min_confirmations=1).",
        },
        "notes": [
            "Raw PASS/FAIL/UNKNOWN and Weinstein stage values are retained; missing rows are not treated as failures.",
            "These are research shortlist tiers, not probability estimates or automatic trade recommendations.",
            "No broker orders are placed; execution remains manual only.",
        ],
    }
