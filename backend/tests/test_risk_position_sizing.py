import pytest

from app.risk.position_sizing import calculate_position_size


def test_position_size_uses_one_percent_of_one_million():
    result = calculate_position_size(
        capital_inr=1_000_000, risk_pct=1, entry_price=500, stop_price=450
    )
    assert result.risk_budget_inr == 10_000
    assert result.quantity == 200
    assert result.planned_risk_inr == 10_000
    assert result.capital_required_inr == 100_000


def test_position_size_rounds_down_to_whole_shares():
    result = calculate_position_size(
        capital_inr=1_000_000, risk_pct=1, entry_price=510, stop_price=450
    )
    assert result.quantity == 166
    assert result.planned_risk_inr <= result.risk_budget_inr


@pytest.mark.parametrize(
    "kwargs",
    [
        {"capital_inr": 0, "risk_pct": 1, "entry_price": 100, "stop_price": 90},
        {"capital_inr": 100_000, "risk_pct": 0, "entry_price": 100, "stop_price": 90},
        {"capital_inr": 100_000, "risk_pct": 1, "entry_price": 100, "stop_price": 100},
        {"capital_inr": 100_000, "risk_pct": 1, "entry_price": 90, "stop_price": 100},
    ],
)
def test_invalid_inputs_are_rejected(kwargs):
    with pytest.raises(ValueError):
        calculate_position_size(**kwargs)
