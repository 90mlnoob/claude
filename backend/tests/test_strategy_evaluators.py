from app.strategies.minervini.template import evaluate_minervini
from app.strategies.weinstein.stages import classify_weinstein_stage


def test_minervini_passes_all_eight_conditions():
    snapshot = {
        "close": 150, "sma_50": 140, "sma_150": 130, "sma_200": 120,
        "pct_above_52w_low": 45, "pct_from_52w_high": -8, "rs_percentile": 85,
    }
    result = evaluate_minervini(snapshot, sma_200_20_sessions_ago=118)
    assert result["status"] == "PASS"
    assert result["score"] == 100
    assert result["passed_conditions"] == 8
    assert result["unknown_conditions"] == 0


def test_minervini_missing_rs_is_unknown_not_zero():
    snapshot = {
        "close": 150, "sma_50": 140, "sma_150": 130, "sma_200": 120,
        "pct_above_52w_low": 45, "pct_from_52w_high": -8, "rs_percentile": None,
    }
    result = evaluate_minervini(snapshot, sma_200_20_sessions_ago=118)
    assert result["status"] == "NOT_EVALUABLE"
    assert result["unknown_conditions"] == 1
    assert result["conditions"][-1]["state"] == "UNKNOWN"


def test_minervini_fails_known_trend_template_condition():
    snapshot = {
        "close": 110, "sma_50": 115, "sma_150": 120, "sma_200": 125,
        "pct_above_52w_low": 20, "pct_from_52w_high": -35, "rs_percentile": 40,
    }
    result = evaluate_minervini(snapshot, sma_200_20_sessions_ago=126)
    assert result["status"] == "FAIL"
    assert result["failed_conditions"] >= 1


def test_weinstein_stage_two_and_four():
    stage2 = classify_weinstein_stage({
        "close": 120, "weekly_sma_30": 110,
        "weekly_sma_30_slope_4w_pct": 2.5,
        "pct_from_52w_high": -5, "weekly_history_bars": 50,
    })
    assert stage2["stage"] == "STAGE_2"

    stage4 = classify_weinstein_stage({
        "close": 90, "weekly_sma_30": 100,
        "weekly_sma_30_slope_4w_pct": -2.5,
        "pct_from_52w_high": -45, "weekly_history_bars": 50,
    })
    assert stage4["stage"] == "STAGE_4"


def test_weinstein_insufficient_history_is_not_evaluable():
    result = classify_weinstein_stage({
        "close": 120, "weekly_sma_30": 110,
        "weekly_sma_30_slope_4w_pct": 2.5,
        "pct_from_52w_high": -5, "weekly_history_bars": 20,
    })
    assert result["status"] == "NOT_EVALUABLE"
    assert result["stage"] is None
