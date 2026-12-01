from datetime import date, timedelta
from app.market.regime import classify_regime, calculate_daily_breadth
from app.market.sector_rotation import rank_sector_indices
from app.fundamentals.can_slim import evaluate_can_slim
from app.ipo.tracker import classify_listing, calculate_listing_returns
from app.risk.portfolio import build_trade_plan
from app.backtesting.engine import run_backtest


def test_regime_classification_and_breadth():
    result=classify_regime(pct_above_50=80,pct_above_150=75,pct_above_200=72,index_above_50=True,index_above_200=True)
    assert result["regime"]=="RISK_ON"
    rows=[{"trade_date":date(2026,1,1),"close":110,"sma_50":100,"sma_150":None,"sma_200":100},
          {"trade_date":date(2026,1,1),"close":90,"sma_50":100,"sma_150":100,"sma_200":None}]
    breadth=calculate_daily_breadth(rows)[0]
    assert breadth["pct_above_50"]==50 and breadth["pct_above_150"]==0


def test_sector_rotation_ranks_leader():
    start=date(2025,1,1); rows=[]
    for code,growth in (("NIFTY_IT",1.003),("NIFTY_BANK",1.001)):
        for i in range(70):
            rows.append({"index_code":code,"trade_date":start+timedelta(days=i),"close":100*growth**i})
    ranked=rank_sector_indices(rows)
    assert ranked[0]["index_code"]=="NIFTY_IT" and ranked[0]["rank"]==1


def test_can_slim_missing_data_is_not_zero():
    result=evaluate_can_slim({"quarterly_eps_growth_yoy_pct":30,"annual_eps_growth_3y_pct":30,"sales_growth_yoy_pct":25,"rs_percentile":90})
    assert result["status"]=="NOT_EVALUABLE" and result["coverage"]=="4/7"
    assert evaluate_can_slim({})["status"]=="NOT_EVALUABLE"


def test_ipo_history_and_returns():
    d=date(2026,1,1)
    assert classify_listing(listing_date=d,as_of=d+timedelta(days=30),board="SME",observations=10)["history_status"]=="INSUFFICIENT_HISTORY"
    bars=[{"trade_date":d,"close":100},{"trade_date":d+timedelta(days=1),"close":110}]
    assert calculate_listing_returns(bars,d)["listing_return_pct"]==10


def test_trade_plan_enforces_portfolio_heat():
    plan=build_trade_plan(symbol="ABC",capital_inr=1_000_000,risk_pct=1,entry_price=100,stop_price=90,target_price=130,
        open_positions=[{"risk_inr":59000}],max_heat_pct=6)
    assert plan["status"]=="REVIEW_REQUIRED" and "PORTFOLIO_HEAT_LIMIT_EXCEEDED" in plan["warnings"]


def test_backtest_enters_next_open_and_stops_conservatively():
    d=date(2026,1,1)
    bars=[{"trade_date":d,"symbol":"ABC","open":100,"high":101,"low":99,"close":100,"atr_14":2},
          {"trade_date":d+timedelta(days=1),"symbol":"ABC","open":100,"high":101,"low":99,"close":100,"atr_14":2},
          {"trade_date":d+timedelta(days=2),"symbol":"ABC","open":100,"high":110,"low":95,"close":105,"atr_14":2}]
    result=run_backtest(bars,[{"symbol":"ABC","signal_date":d,"status":"BREAKOUT"}],initial_capital=100000,risk_pct=1)
    assert result["trade_count"]==1
    assert result["trades"][0]["entry_date"]==d+timedelta(days=1)
    assert result["trades"][0]["exit_reason"]=="STOP"


def test_composite_score_renormalizes_missing_and_hard_gates_liquidity():
    from app.strategies.scoring import score_candidate
    result=score_candidate(components={"relative_strength":90,"minervini_trend_template":100,"sector_strength":None},avg_turnover_inr=50_000_000)
    assert result["score"]>90 and result["coverage_pct"]<100 and result["status"]=="ELIGIBLE_FOR_REVIEW"
    rejected=score_candidate(components={"relative_strength":90},avg_turnover_inr=1_000_000)
    assert rejected["status"]=="REJECTED" and "BELOW_MINIMUM_LIQUIDITY" in rejected["reason_codes"]


def test_trade_plan_caps_quantity_by_available_cash():
    plan=build_trade_plan(symbol="WIDE",capital_inr=10000,risk_pct=1,entry_price=100,stop_price=99.9,target_price=101)
    assert plan["quantity"]==100
    assert plan["capital_required_inr"]==10000
    assert "POSITION_CAPPED_BY_AVAILABLE_CAPITAL" in plan["warnings"]


def test_backtest_respects_aggregate_portfolio_heat():
    d=date(2026,2,1)
    bars=[]; signals=[]
    for symbol in ("AAA","BBB"):
        bars.extend([
            {"trade_date":d,"symbol":symbol,"open":100,"high":101,"low":99,"close":100,"atr_14":2},
            {"trade_date":d+timedelta(days=1),"symbol":symbol,"open":100,"high":101,"low":99,"close":100,"atr_14":2},
            {"trade_date":d+timedelta(days=2),"symbol":symbol,"open":100,"high":101,"low":99,"close":100,"atr_14":2},
        ])
        signals.append({"symbol":symbol,"signal_date":d,"status":"BREAKOUT"})
    result=run_backtest(bars,signals,initial_capital=100000,risk_pct=1,max_portfolio_heat_pct=1,max_positions=8)
    # Only one 1%-risk position can be opened; the second cannot exceed aggregate heat.
    assert result["equity_curve"][1]["open_positions"]==1


def test_backtest_applies_half_percent_total_round_trip_cost():
    d=date(2026,3,1)
    bars=[
        {"trade_date":d,"symbol":"COST","open":100,"high":101,"low":99,"close":100,"atr_14":2},
        {"trade_date":d+timedelta(days=1),"symbol":"COST","open":100,"high":101,"low":99,"close":100,"atr_14":2},
        {"trade_date":d+timedelta(days=2),"symbol":"COST","open":100,"high":101,"low":99,"close":100,"atr_14":2},
    ]
    result=run_backtest(bars,[{"symbol":"COST","signal_date":d,"status":"BREAKOUT"}],
                        initial_capital=100000,risk_pct=1,round_trip_cost_pct=0.5)
    assumptions=result["cost_assumptions"]
    assert assumptions["round_trip_cost_pct"]==0.5
    assert assumptions["estimated_cost_per_side_pct"]==0.25
    assert assumptions["model"]=="ALL_IN_ROUND_TRIP_PERCENT"
