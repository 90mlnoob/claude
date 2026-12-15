from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_is_research_only_and_nse_configured():
    response = client.get('/health')
    assert response.status_code == 200
    payload = response.json()
    assert payload['market_universe'] == 'NSE'
    assert payload['trading_enabled'] is False


def test_risk_profile_matches_user_configuration():
    response = client.get('/api/v1/config/risk-profile')
    assert response.status_code == 200
    payload = response.json()
    assert payload['base_capital_inr'] == 1_000_000
    assert payload['risk_per_trade_pct'] == 1
    assert payload['planned_risk_amount_inr'] == 10_000
    assert payload['execution_mode'] == 'manual_only'


def test_strategy_signals_endpoint_reads_latest_sql_snapshot(monkeypatch):
    from datetime import date, datetime
    from sqlalchemy import create_engine, insert
    from sqlalchemy.pool import StaticPool
    from app.api import routes
    from app.strategies.engine import metadata, strategy_runs, strategy_signals

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    metadata.create_all(engine)
    with engine.begin() as conn:
        run_id = conn.execute(insert(strategy_runs).values(
            strategy_code="MINERVINI_TREND_TEMPLATE", end_date=date(2026, 11, 17),
            series="EQ", started_at=datetime(2026, 11, 17), status="COMPLETED",
            rows_evaluated=1, pass_count=1, fail_count=0, not_evaluable_count=0,
            calculation_version="1.0.0",
        )).inserted_primary_key[0]
        conn.execute(insert(strategy_signals).values(
            signal_date=date(2026, 11, 17), symbol="AAA", series="EQ",
            strategy_code="MINERVINI_TREND_TEMPLATE", run_id=run_id,
            status="PASS", stage=None, score=100,
            conditions_json=[{"name": "test", "state": "PASS"}],
            explanation="8/8 conditions pass", calculation_version="1.0.0",
            calculated_at=datetime(2026, 11, 17),
        ))
    monkeypatch.setattr(routes, "_market_engine", lambda: engine)
    response = client.get("/api/v1/strategies/MINERVINI/signals")
    assert response.status_code == 200
    payload = response.json()
    assert payload["signal_date"] == "2026-11-17"
    assert payload["signals"][0]["symbol"] == "AAA"
    assert payload["signals"][0]["status"] == "PASS"


def test_dashboard_is_served_from_same_origin():
    from fastapi.testclient import TestClient
    from app.main import app
    client=TestClient(app)
    response=client.get('/dashboard/')
    assert response.status_code==200
    assert 'Market Intelligence' in response.text
    assert 'RS Blue Dot' in response.text
    assert 'Multi-strategy confluence' in response.text
    assert 'Screener universe diagnostics' in response.text
    app_js = client.get('/dashboard/app.js')
    assert app_js.status_code == 200
    assert '/api/v1/market/rs-blue-dots' in app_js.text
    assert '/api/v1/market/multi-strategy-shortlist' in app_js.text
    assert '/api/v1/screener/diagnostics' in app_js.text


def test_trade_plan_api_returns_manual_review_payload():
    from fastapi.testclient import TestClient
    from app.main import app
    client=TestClient(app)
    response=client.post('/api/v1/risk/trade-plan',json={
        'symbol':'TEST','entry_price':100,'stop_price':95,'target_price':115,
        'capital_inr':1000000,'risk_pct':1
    })
    assert response.status_code==200
    body=response.json()
    assert body['quantity']==2000
    assert body['planned_risk_inr']==10000
    assert body['reward_risk']==3


def test_manual_portfolio_journal_open_close_and_summary(monkeypatch):
    from datetime import date, datetime
    from sqlalchemy import create_engine, insert
    from sqlalchemy.pool import StaticPool
    from app.api import routes
    from app.data.bhavcopy import metadata as market_metadata, daily_ohlcv
    from app.portfolio.journal import metadata as portfolio_metadata, paper_trades
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    market_metadata.create_all(engine)
    portfolio_metadata.create_all(engine)
    monkeypatch.setattr(routes, "_market_engine", lambda: engine)
    opened = client.post("/api/v1/portfolio/trades", json={
        "symbol": "TEST", "entry_date": "2026-11-17", "entry_price": 100,
        "quantity": 100, "initial_stop": 95, "target_price": 115, "sector": "IT"
    })
    assert opened.status_code == 200
    trade_id = opened.json()["trade_id"]
    with engine.begin() as conn:
        conn.execute(insert(daily_ohlcv).values(trade_date=date(2026,11,18), symbol="TEST", series="EQ",
            open=101, high=106, low=100, close=105, volume=10000, source_format="TEST",
            ingested_at=datetime(2026,11,18)))
    summary = client.get("/api/v1/portfolio").json()
    assert summary["open_positions"] == 1
    assert summary["open_risk_inr"] == 500
    assert summary["unrealized_pnl_inr"] == 500
    closed = client.post(f"/api/v1/portfolio/trades/{trade_id}/close", json={
        "exit_date": "2026-11-19", "exit_price": 110
    })
    assert closed.status_code == 200 and closed.json()["realized_pnl_inr"] == 1000
    again = client.post(f"/api/v1/portfolio/trades/{trade_id}/close", json={
        "exit_date": "2026-11-20", "exit_price": 111
    })
    assert again.status_code == 409


def test_portfolio_rejects_invalid_long_trade():
    response = client.post("/api/v1/portfolio/trades", json={
        "symbol": "BAD", "entry_date": "2026-11-17", "entry_price": 100,
        "quantity": 10, "initial_stop": 105
    })
    assert response.status_code == 400


def test_data_quality_endpoint_runs_portable_checks(monkeypatch):
    from datetime import date, datetime
    from sqlalchemy import create_engine, insert
    from sqlalchemy.pool import StaticPool
    from app.api import routes
    from app.data.bhavcopy import metadata, daily_ohlcv
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(insert(daily_ohlcv).values(trade_date=date(2026,11,17), symbol="AAA", series="EQ",
            open=100, high=105, low=99, close=103, volume=1000, source_format="TEST", ingested_at=datetime(2026,11,17)))
    monkeypatch.setattr(routes, "_market_engine", lambda: engine)
    result = client.get("/api/v1/data/quality").json()
    assert result["status"] == "BASIC_CHECKS_PASSED"
    assert result["total_bars"] == 1 and result["invalid_ohlcv_rows"] == 0


def test_broker_cost_estimator_api():
    response = client.post("/api/v1/brokers/estimate-costs", json={
        "broker": "ZERODHA", "product": "DELIVERY",
        "buy_value_inr": 100000, "sell_value_inr": 102000, "dp_charge_inr": 15.34
    })
    assert response.status_code == 200
    body = response.json()
    assert body["broker"] == "ZERODHA"
    assert body["charges_inr"]["brokerage"] == 0
    assert body["estimated_total_charges_inr"] > 0



def test_rs_blue_dots_api_uses_latest_indicator_universe_and_returns_diagnostics(monkeypatch):
    from datetime import date, datetime, timedelta
    from sqlalchemy import create_engine, insert
    from sqlalchemy.pool import StaticPool
    from app.api import routes
    from app.data.bhavcopy import metadata as market_metadata, daily_ohlcv
    from app.indicators.engine import metadata as indicator_metadata, index_ohlcv, indicator_snapshots

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    market_metadata.create_all(engine)
    indicator_metadata.create_all(engine)
    start = date(2025, 1, 1)
    benchmark_rows = []
    stock_rows = []
    for i in range(261):
        day = start + timedelta(days=i)
        benchmark_close = 125.0 if i == 100 else 100.0
        stock_close = 120.0 if i == 100 else 115.0 if i == 259 else 114.0 if i == 260 else 100.0
        benchmark_rows.append({
            "trade_date": day, "index_code": "NIFTY_50", "open": benchmark_close,
            "high": benchmark_close, "low": benchmark_close, "close": benchmark_close,
            "recorded_at": datetime(2026, 1, 1),
        })
        stock_rows.append({
            "trade_date": day, "symbol": "LEADER", "series": "EQ", "open": stock_close,
            "high": stock_close, "low": stock_close, "close": stock_close, "volume": 10000,
            "source_format": "TEST", "ingested_at": datetime(2026, 1, 1),
        })
    with engine.begin() as conn:
        conn.execute(insert(index_ohlcv), benchmark_rows)
        conn.execute(insert(daily_ohlcv), stock_rows)
        conn.execute(insert(indicator_snapshots).values(
            trade_date=start + timedelta(days=260), symbol="LEADER", series="EQ",
            price_basis="RAW", close=114, history_bars=261, weekly_history_bars=52,
            benchmark_code="NIFTY_50", calculation_version="test",
            calculated_at=datetime(2026, 1, 1),
        ))
    monkeypatch.setattr(routes, "_market_engine", lambda: engine)

    response = client.get("/api/v1/market/rs-blue-dots?active_sessions=10&lookback_sessions=252")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["signals"][0]["symbol"] == "LEADER"
    assert payload["signals"][0]["status"] == "BLUE_DOT"
    assert payload["counts"]["BLUE_DOT"] == 1
    assert payload["indicator_universe_count"] == 1
    assert payload["data_quality"]["benchmark_sessions"] == 261
    coverage = payload["data_quality"]["matched_session_coverage"]
    assert coverage["symbols_with_stock_rows"] == 1
    assert coverage["symbols_with_any_matched_sessions"] == 1
    assert coverage["symbols_with_required_sessions"] == 1


def test_rs_blue_dots_includes_universe_symbols_with_no_price_rows(monkeypatch):
    from datetime import date, datetime, timedelta
    from sqlalchemy import create_engine, insert
    from sqlalchemy.pool import StaticPool
    from app.api import routes
    from app.data.bhavcopy import metadata as market_metadata, daily_ohlcv
    from app.indicators.engine import metadata as indicator_metadata, indicator_snapshots, index_ohlcv

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    market_metadata.create_all(engine)
    indicator_metadata.create_all(engine)
    start = date(2025, 1, 1)
    benchmark = [{
        "trade_date": start + timedelta(days=i), "index_code": "NIFTY_50",
        "open": 100, "high": 100, "low": 100, "close": 100,
        "recorded_at": datetime(2026, 1, 1),
    } for i in range(261)]
    with engine.begin() as conn:
        conn.execute(insert(index_ohlcv), benchmark)
        # Establish the latest EQ market session while keeping the selected
        # indicator-universe symbol itself without any OHLCV rows.
        conn.execute(insert(daily_ohlcv).values(
            trade_date=start + timedelta(days=260), symbol="OUTSIDE_UNIVERSE", series="EQ",
            open=100, high=100, low=100, close=100, volume=1000,
            source_format="TEST", ingested_at=datetime(2026, 1, 1),
        ))
        conn.execute(insert(indicator_snapshots).values(
            trade_date=start + timedelta(days=260), symbol="NO_PRICE_ROWS", series="EQ",
            price_basis="RAW", close=100, history_bars=0, weekly_history_bars=0,
            benchmark_code="NIFTY_50", calculation_version="test",
            calculated_at=datetime(2026, 1, 1),
        ))
    monkeypatch.setattr(routes, "_market_engine", lambda: engine)
    response = client.get("/api/v1/market/rs-blue-dots?include_inactive=true")
    assert response.status_code == 200
    payload = response.json()
    assert payload["indicator_universe_count"] == 1
    assert payload["counts"]["NOT_EVALUABLE"] == 1
    assert payload["signals"][0]["symbol"] == "NO_PRICE_ROWS"
    assert payload["signals"][0]["matched_sessions"] == 0
    assert payload["data_quality"]["matched_session_coverage"]["symbols_with_zero_matched_sessions"] == 1


def test_rs_blue_dots_api_validates_window_and_pagination():
    response = client.get("/api/v1/market/rs-blue-dots?active_sessions=0")
    assert response.status_code == 400
    response = client.get("/api/v1/market/rs-blue-dots?limit=1001")
    assert response.status_code == 400
    response = client.get("/api/v1/market/rs-blue-dots?offset=-1")
    assert response.status_code == 400
