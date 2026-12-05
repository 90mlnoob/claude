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



def test_minervini_unknown_conditions_include_specific_missing_input_reasons():
    snapshot = {
        "close": 150, "sma_50": 140, "sma_150": 130, "sma_200": 120,
        "pct_above_52w_low": 45, "pct_from_52w_high": -8,
        "rs_percentile": None, "relative_strength_63": -2,
        "relative_strength_126": -4, "relative_strength_252": None,
    }
    result = evaluate_minervini(snapshot, sma_200_20_sessions_ago=118)
    rs_condition = next(c for c in result["conditions"] if c["name"] == "relative_strength_percentile")
    assert result["status"] == "NOT_EVALUABLE"
    assert rs_condition["reason_code"] == "MISSING_RS_COMPONENT"
    assert rs_condition["missing_inputs"] == ["relative_strength_252"]


def test_traderlion_rs_reports_missing_reference_component_without_changing_status():
    from app.strategies.traderlion.relative_strength import evaluate_rs_leadership

    result = evaluate_rs_leadership({
        "rs_percentile": None,
        "relative_strength_63": -2,
        "relative_strength_126": -4,
        "relative_strength_252": None,
    }, prior_percentile=None)
    percentile = next(c for c in result["conditions"] if c["name"] == "rs_percentile")
    positive = next(c for c in result["conditions"] if c["name"] == "positive_rs_63_126_252")
    assert result["status"] == "NOT_EVALUABLE"
    assert percentile["reason_code"] == "MISSING_RS_COMPONENT"
    assert positive["missing_inputs"] == ["relative_strength_252"]


def test_traderlion_rs_reports_missing_cross_sectional_percentile_separately():
    from app.strategies.traderlion.relative_strength import evaluate_rs_leadership

    result = evaluate_rs_leadership({
        "rs_percentile": None,
        "relative_strength_63": 2,
        "relative_strength_126": 4,
        "relative_strength_252": 8,
    }, prior_percentile=None)
    percentile = next(c for c in result["conditions"] if c["name"] == "rs_percentile")
    assert percentile["reason_code"] == "MISSING_RS_PERCENTILE"
