from app.data.nse_sector_index_history import normalize_index_history


def test_normalize_nselib_index_data_columns():
    rows = normalize_index_history([
        {
            "INDEX_NAME": "NIFTY BANK",
            "OPEN_INDEX_VAL": 64519.70,
            "HIGH_INDEX_VAL": 64843.45,
            "CLOSE_INDEX_VAL": 64081.75,
            "LOW_INDEX_VAL": 63950.05,
            "TURN_OVER": 9507.95,
            "TRADED_QTY": 241492029,
            "TIMESTAMP": "15-DEC-2026",
        }
    ])

    assert rows == [
        {
            "date": "2026-12-15",
            "open": 64519.70,
            "high": 64843.45,
            "low": 63950.05,
            "close": 64081.75,
            "volume": 241492029,
            "turnover": 95079500000.0,
        }
    ]
