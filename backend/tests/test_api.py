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
    assert client.get('/dashboard/app.js').status_code==200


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

