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


from datetime import date, datetime, timedelta

import pytest

from app.data.nse_sector_index_history import fetch_index_history_in_chunks


def _api_row(day):
    return {
        "TIMESTAMP": day.strftime("%d-%b-%Y").upper(),
        "OPEN_INDEX_VAL": 100.0,
        "HIGH_INDEX_VAL": 102.0,
        "LOW_INDEX_VAL": 99.0,
        "CLOSE_INDEX_VAL": 101.0,
        "TRADED_QTY": 1000,
        "TURN_OVER": 1.0,
    }


class _FakeIndexApi:
    def __init__(self, *, empty_windows=()):
        self.calls = []
        self.empty_windows = set(empty_windows)

    def index_data(self, *, index, from_date, to_date):
        start = datetime.strptime(from_date, "%d-%m-%Y").date()
        end = datetime.strptime(to_date, "%d-%m-%Y").date()
        self.calls.append((index, start, end))
        if (start, end) in self.empty_windows:
            return []
        rows = []
        day = start
        while day <= end:
            if day.weekday() < 5:
                rows.append(_api_row(day))
            day += timedelta(days=1)
        # Reproduce the observed upstream behaviour: one request cannot
        # return more than 70 records, even when a much longer range is asked.
        return rows[:70]


def test_chunked_fetch_collects_full_year_beyond_upstream_70_row_limit():
    api = _FakeIndexApi()
    rows, chunks = fetch_index_history_in_chunks(
        api, index_name="Nifty Auto",
        from_date=date(2025, 1, 1), to_date=date(2025, 12, 31),
    )

    assert chunks >= 7
    assert len(rows) > 240
    assert rows[0]["date"] == "2025-01-01"
    assert rows[-1]["date"] == "2025-12-31" or rows[-1]["date"] == "2025-12-30"
    assert len({row["date"] for row in rows}) == len(rows)
    assert all((end - start).days <= 60 for _, start, end in api.calls)


def test_chunked_fetch_rejects_empty_window_after_history_started():
    api = _FakeIndexApi()
    first_start = date(2025, 1, 1)
    first_end = date(2025, 3, 1)
    api.empty_windows.add((first_end + timedelta(days=1), first_end + timedelta(days=60)))

    with pytest.raises(ValueError, match="no history returned for window"):
        fetch_index_history_in_chunks(
            api, index_name="Nifty Auto",
            from_date=first_start, to_date=date(2025, 6, 30),
        )


def test_chunked_fetch_allows_pre_inception_empty_windows():
    api = _FakeIndexApi()
    api.empty_windows.add((date(2025, 1, 1), date(2025, 3, 1)))
    rows, _ = fetch_index_history_in_chunks(
        api, index_name="New Sector Index",
        from_date=date(2025, 1, 1), to_date=date(2025, 6, 30),
    )
    assert rows
    assert rows[0]["date"] >= "2025-03-02"


from app.data.nse_sector_index_history import _effective_index_start


def test_full_history_uses_requested_start_even_when_newer_rows_exist():
    requested = date(2025, 1, 1)
    latest_existing = date(2026, 4, 16)

    assert _effective_index_start(
        requested, latest_existing, full_history=True
    ) == requested


def test_incremental_history_keeps_ten_day_overlap():
    requested = date(2025, 1, 1)
    latest_existing = date(2026, 4, 16)

    assert _effective_index_start(
        requested, latest_existing, full_history=False
    ) == date(2026, 4, 6)


def test_full_history_without_existing_rows_uses_requested_start():
    requested = date(2025, 1, 1)

    assert _effective_index_start(
        requested, None, full_history=True
    ) == requested


def test_chunked_fetch_handles_one_day_final_window():
    api = _FakeIndexApi()
    rows, chunks = fetch_index_history_in_chunks(
        api, index_name="Nifty Auto",
        from_date=date(2025, 1, 1), to_date=date(2025, 3, 2),
        chunk_days=60,
    )

    assert rows[-1]["date"] == "2025-03-02"
    assert chunks == 1
    assert (api.calls[0][2] - api.calls[0][1]).days == 61


def test_chunked_fetch_handles_single_requested_date():
    api = _FakeIndexApi()
    target = date(2025, 3, 3)
    rows, chunks = fetch_index_history_in_chunks(
        api, index_name="Nifty Auto", from_date=target, to_date=target,
    )

    assert chunks == 1
    assert rows[-1]["date"] == target.isoformat()
    assert api.calls[0][1] == target - timedelta(days=1)
    assert api.calls[0][2] == target


import io
import json

from app.data.nse_sector_index_history import (
    fetch_niftyindices_history_in_chunks,
    _niftyindices_index_name,
)


def test_niftyindices_fallback_parses_official_ohlc_response():
    calls = []

    def fake_opener(request, timeout):
        calls.append((request, timeout))
        payload = {
            "d": json.dumps([{
                "INDEX_NAME": "NIFTY CHEMICALS",
                "HistoricalDate": "15 Dec 2026",
                "OPEN": "29792.00",
                "HIGH": "29800.90",
                "LOW": "29545.65",
                "CLOSE": "29650.30",
            }])
        }
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    rows, chunks = fetch_niftyindices_history_in_chunks(
        "Nifty Chemicals",
        from_date=date(2026, 12, 15),
        to_date=date(2026, 12, 15),
        opener=fake_opener,
    )

    assert chunks == 1
    assert rows == [{
        "date": "2026-12-15",
        "open": 29792.0,
        "high": 29800.9,
        "low": 29545.65,
        "close": 29650.3,
        "volume": "",
        "turnover": "",
    }]
    request, timeout = calls[0]
    assert request.full_url.endswith("getHistoricaldatatabletoString")
    assert timeout == 45
    assert "'name':'NIFTY CHEMICALS'" in json.loads(request.data)["cinfo"]


def test_niftyindices_fallback_splits_multi_year_ranges():
    calls = []

    def fake_opener(request, timeout):
        calls.append(request)
        return io.BytesIO(json.dumps({"d": "[]"}).encode("utf-8"))

    rows, chunks = fetch_niftyindices_history_in_chunks(
        "Nifty Oil and Gas",
        from_date=date(2025, 1, 1),
        to_date=date(2026, 12, 15),
        opener=fake_opener,
    )

    assert rows == []
    assert chunks == 2
    assert len(calls) == 2
    assert "'name':'NIFTY OIL & GAS'" in json.loads(calls[0].data)["cinfo"]


def test_niftyindices_fallback_does_not_fill_missing_ohlc_from_close():
    def fake_opener(request, timeout):
        payload = {"d": json.dumps([{
            "INDEX_NAME": "NIFTY CHEMICALS",
            "HistoricalDate": "15 Dec 2026",
            "OPEN": "-",
            "HIGH": "29800.90",
            "LOW": "29545.65",
            "CLOSE": "29650.30",
        }])}
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    with pytest.raises(ValueError, match="Required OHLC field is missing"):
        fetch_niftyindices_history_in_chunks(
            "Nifty Chemicals",
            from_date=date(2026, 12, 15),
            to_date=date(2026, 12, 15),
            opener=fake_opener,
        )


def test_niftyindices_names_map_known_nselib_display_names():
    assert _niftyindices_index_name("Nifty500 Healthcare") == "NIFTY500 HEALTHCARE"
    assert _niftyindices_index_name("Nifty MidSmall IT & Telecom") == "NIFTY MIDSMALL IT & TELECOM"
