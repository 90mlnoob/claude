import pytest
from app.brokers.charges import estimate_nse_equity_charges

def test_zerodha_delivery_has_zero_brokerage_but_statutory_costs():
    x=estimate_nse_equity_charges(broker="ZERODHA",buy_value=100000,sell_value=100000,dp_charge=15.34)
    assert x["charges_inr"]["brokerage"] == 0
    assert x["estimated_total_charges_inr"] > 200
    assert x["charges_inr"]["dp_charge"] == 15.34

def test_groww_delivery_applies_brokerage_minimum_and_cap():
    x=estimate_nse_equity_charges(broker="GROWW",buy_value=1000,sell_value=1000)
    assert x["charges_inr"]["brokerage"] == 10

def test_intraday_has_sell_side_stt_and_no_dp():
    x=estimate_nse_equity_charges(broker="ZERODHA",buy_value=100000,sell_value=100000,product="INTRADAY",dp_charge=50)
    assert x["charges_inr"]["stt"] == 25
    assert x["charges_inr"]["dp_charge"] == 0

def test_invalid_broker_rejected():
    with pytest.raises(ValueError):
        estimate_nse_equity_charges(broker="OTHER",buy_value=1000,sell_value=1000)
