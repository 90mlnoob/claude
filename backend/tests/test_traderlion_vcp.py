from datetime import date, timedelta

from app.strategies.traderlion.relative_strength import evaluate_rs_leadership
from app.strategies.vcp.pattern import evaluate_vcp


def test_traderlion_rs_requires_rank_strength_and_improvement():
    snapshot = {
        "rs_percentile": 91,
        "relative_strength_63": 4.0,
        "relative_strength_126": 8.0,
        "relative_strength_252": 12.0,
    }
    result = evaluate_rs_leadership(snapshot, prior_percentile=87)
    assert result["status"] == "PASS"
    assert len(result["conditions"]) == 3


def test_traderlion_rs_missing_history_is_not_evaluable():
    result = evaluate_rs_leadership({"rs_percentile": 90}, prior_percentile=None)
    assert result["status"] == "NOT_EVALUABLE"


def test_vcp_detects_shrinking_ranges_and_volume_dryup_without_lookahead():
    bars = []
    start = date(2026, 1, 1)
    # 20-session lead-in, then four 10-session contraction windows.
    windows = [(110, 90), (108, 96), (106, 100), (105, 102)]
    for i in range(20):
        bars.append({"trade_date": start + timedelta(days=i), "high": 110.0,
                     "low": 100.0, "close": 105.0, "volume": 1000})
    idx = 20
    for high, low in windows:
        for j in range(10):
            bars.append({"trade_date": start + timedelta(days=idx),
                         "high": high, "low": low, "close": (high + low) / 2,
                         "volume": 300 if idx >= 50 else 1000})
            idx += 1
    # Add a distinct current session; all four contractions are complete as
    # of the prior close. Current close remains below that prior pivot.
    bars.append({"trade_date": start + timedelta(days=60), "high": 105.0,
                 "low": 103.0, "close": 104.0, "volume": 300})
    result = evaluate_vcp(bars)
    assert result["status"] == "SETUP"
    assert result["conditions"][0]["passed"] is True
    assert result["conditions"][1]["passed"] is True


def test_vcp_breakout_uses_prior_pivot_not_current_day_high():
    bars = []
    start = date(2026, 1, 1)
    windows = [(110, 90), (108, 96), (106, 100), (105, 102)]
    for i in range(20):
        bars.append({"trade_date": start + timedelta(days=i), "high": 110.0,
                     "low": 100.0, "close": 105.0, "volume": 1000})
    idx = 20
    for high, low in windows:
        for _ in range(10):
            bars.append({"trade_date": start + timedelta(days=idx), "high": high,
                         "low": low, "close": (high + low) / 2,
                         "volume": 300 if idx >= 50 else 1000})
            idx += 1
    bars.append({"trade_date": start + timedelta(days=60), "high": 200.0,
                 "low": 103.0, "close": 107.0, "volume": 3000})
    result = evaluate_vcp(bars)
    assert result["status"] == "BREAKOUT"
    pivot_condition = next(c for c in result["conditions"] if c["name"] == "price_near_pivot")
    assert pivot_condition["value"] > 0


def test_traderlion_known_failure_is_fail_even_if_another_condition_is_unknown():
    snapshot = {
        "rs_percentile": 51.78,
        "relative_strength_63": -2.0,
        "relative_strength_126": 3.0,
        "relative_strength_252": 4.0,
    }
    result = evaluate_rs_leadership(snapshot, prior_percentile=None)
    assert result["status"] == "FAIL"
    assert any(c["passed"] is False for c in result["conditions"])
    assert any(c["passed"] is None for c in result["conditions"])

