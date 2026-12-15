from datetime import date

from sqlalchemy import create_engine, select

from app.data.nse_universe_sync import (
    index_catalog, index_memberships, normalize_constituents, persist_snapshot,
    universe_symbols, sync_runs,
)
from app.market.sector_rotation import rank_sector_constituents


class FakeFrame:
    def __init__(self, rows):
        self.rows = rows

    def to_dict(self, orient="records"):
        assert orient == "records"
        return self.rows


def test_normalize_sector_constituents_handles_nselib_columns_and_filters_non_eq():
    rows = normalize_constituents(FakeFrame([
        {"Company Name": "ABC Ltd", "Industry": "Banks", "Symbol": "ABC", "Series": "EQ", "ISIN Code": "INE123456789"},
        {"Company Name": "ABC SME", "Industry": "Banks", "Symbol": "ABCSME", "Series": "SM", "ISIN Code": "INE123456788"},
        {"Company Name": "Missing", "Series": "EQ"},
    ]), index_name="Nifty Bank", category="SectoralIndices", snapshot_date=date(2026, 11, 27))
    assert len(rows) == 1
    assert rows[0]["symbol"] == "ABC"
    assert rows[0]["sector_name"] == "Nifty Bank"
    assert rows[0]["industry"] == "Banks"


def test_persist_snapshot_keeps_index_and_universe_memberships():
    engine = create_engine("sqlite:///:memory:")
    for table in (index_catalog, index_memberships, universe_symbols, sync_runs):
        table.create(engine)
    d = date(2026, 11, 27)
    rows = normalize_constituents(FakeFrame([
        {"Company Name": "ABC Ltd", "Industry": "Banks", "Symbol": "ABC", "Series": "EQ", "ISIN Code": "INE123456789"},
    ]), index_name="Nifty Bank", category="SectoralIndices", snapshot_date=d)
    symbols = [{"snapshot_date": d, "symbol": "ABC", "series": "EQ", "company_name": "ABC Ltd",
                "isin": "INE123456789", "listing_date": None, "face_value": None, "paid_up_value": None,
                "market_lot": None, "source_name": "NSELIB_NSE_EQUITY_LIST", "raw_payload": {},
                "recorded_at": rows[0]["recorded_at"]}]
    result = persist_snapshot(engine, rows, categories=["SectoralIndices"], errors=[], snapshot_date=d, symbols=symbols)
    assert result["status"] == "SUCCEEDED"
    assert result["memberships_loaded"] == 1
    assert result["universe_symbols_loaded"] == 1
    with engine.connect() as conn:
        assert conn.execute(select(index_memberships.c.symbol)).scalar_one() == "ABC"
        assert conn.execute(select(universe_symbols.c.symbol)).scalar_one() == "ABC"


def test_rank_sector_constituents_calculates_equal_weight_returns_and_breadth():
    d = date(2026, 11, 27)
    members = [
        {"index_code": "SECTORALINDICES_NIFTY_BANK", "symbol": "AAA", "sector_name": "Nifty Bank"},
        {"index_code": "SECTORALINDICES_NIFTY_BANK", "symbol": "BBB", "sector_name": "Nifty Bank"},
    ]
    histories = {}
    for symbol, end, sma50, sma200 in (("AAA", 120, 110, 100), ("BBB", 100, 110, 105)):
        bars = []
        for i in range(254):
            bars.append({"trade_date": date(2025, 1, 1), "close": 100.0, "sma_50": None, "sma_200": None})
        bars[-1] = {"trade_date": d, "close": end, "sma_50": sma50, "sma_200": sma200}
        bars[-64] = {"trade_date": date(2025, 1, 2), "close": 100.0, "sma_50": None, "sma_200": None}
        bars[-127] = {"trade_date": date(2025, 1, 3), "close": 100.0, "sma_50": None, "sma_200": None}
        bars[-253] = {"trade_date": date(2025, 1, 4), "close": 100.0, "sma_50": None, "sma_200": None}
        histories[symbol] = bars
    ranked = rank_sector_constituents(members, histories, as_of=d, benchmark_returns={63: 0, 126: 0, 252: 0})
    assert len(ranked) == 1
    assert ranked[0]["sector_name"] == "Nifty Bank"
    assert ranked[0]["pct_above_50dma"] == 50.0
    assert ranked[0]["pct_above_200dma"] == 50.0


def test_fetch_nselib_constituents_uses_broad_and_sectoral_categories(monkeypatch):
    import sys
    from types import SimpleNamespace
    from app.data.nse_universe_sync import fetch_nselib_constituents

    class FakeIndices:
        def index_list(self, index_category):
            return ["Nifty Bank"] if index_category == "SectoralIndices" else ["Nifty 50"]

        def constituent_stock_list(self, index_category, index_name):
            return FakeFrame([{"Company Name": "ABC Ltd", "Industry": "Banks", "Symbol": "ABC",
                               "Series": "EQ", "ISIN Code": "INE123456789"}])

    fake = SimpleNamespace(indices=FakeIndices())
    monkeypatch.setitem(sys.modules, "nselib", fake)
    rows, errors = fetch_nselib_constituents(["SectoralIndices", "BroadMarketIndices"])
    assert not errors
    assert {r["index_code"] for r in rows} == {
        "NIFTY_BANK", "NIFTY_50"
    }
    assert {r["index_category"] for r in rows} == {"SectoralIndices", "BroadMarketIndices"}
    assert {r["index_name"] for r in rows} == {"Nifty Bank", "Nifty 50"}
    assert any(r["sector_name"] == "Nifty Bank" for r in rows)


def test_sync_nse_universe_persists_all_eq_equity_list_and_index_members(monkeypatch):
    import sys
    from types import SimpleNamespace
    from sqlalchemy import create_engine, MetaData, select
    from app.data.nse_universe_sync import (
        index_catalog, index_memberships, universe_symbols, sync_runs, sync_nse_universe,
    )

    class FakeIndices:
        def index_list(self, index_category):
            return ["Nifty Bank"] if index_category == "SectoralIndices" else []

        def constituent_stock_list(self, index_category, index_name):
            return FakeFrame([{"Company Name": "ABC Ltd", "Industry": "Banks", "Symbol": "ABC",
                               "Series": "EQ", "ISIN Code": "INE123456789"}])

    class FakeCapitalMarket:
        def equity_list(self):
            return FakeFrame([
                {"SYMBOL": "ABC", "NAME OF COMPANY": "ABC Ltd", " SERIES": "EQ", "ISIN NUMBER": "INE123456789"},
                {"SYMBOL": "SMECO", "NAME OF COMPANY": "SME Co", " SERIES": "SM", "ISIN NUMBER": "INE123456788"},
            ])

    monkeypatch.setitem(sys.modules, "nselib", SimpleNamespace(indices=FakeIndices(), capital_market=FakeCapitalMarket()))
    engine = create_engine("sqlite:///:memory:")
    # Create using the module's shared metadata, including all sync tables.
    from app.data.nse_universe_sync import metadata
    metadata.create_all(engine)
    result = sync_nse_universe(categories=["SectoralIndices"], engine=engine)
    assert result["universe_symbols_loaded"] == 1
    with engine.connect() as conn:
        assert conn.execute(select(universe_symbols.c.symbol)).scalar_one() == "ABC"
        assert conn.execute(select(index_memberships.c.symbol)).scalar_one() == "ABC"


def test_sector_rotation_prefers_official_sector_index_and_calculates_rrg():
    from datetime import timedelta
    from app.market.sector_rotation import rank_sector_constituents

    start = date(2025, 1, 1)
    benchmark = []
    official = []
    histories = {}
    memberships = [
        {"index_code": "SECTOR_A", "symbol": "AAA", "sector_name": "Sector A"},
        {"index_code": "SECTOR_B", "symbol": "BBB", "sector_name": "Sector B"},
    ]
    for i in range(310):
        d = start + timedelta(days=i)
        # Smooth, rising benchmark and different sector-index paths.
        benchmark.append({"trade_date": d, "close": 100 + i * .10})
        official.append({"trade_date": d, "close": 100 + i * .30})
    # Build a lagging official series for B.
    official_b = [{"trade_date": b["trade_date"], "close": 100 + i * .04}
                  for i, b in enumerate(benchmark)]
    histories["AAA"] = [{"trade_date": b["trade_date"], "close": 100 + i * .20,
                         "sma_50": 110, "sma_200": 105}
                        for i, b in enumerate(benchmark)]
    histories["BBB"] = [{"trade_date": b["trade_date"], "close": 100 + i * .01,
                         "sma_50": 110, "sma_200": 105}
                        for i, b in enumerate(benchmark)]
    ranked = rank_sector_constituents(
        memberships, histories, benchmark_history=benchmark,
        sector_index_histories={"SECTOR_A": official, "SECTOR_B": official_b},
    )
    assert ranked[0]["index_code"] == "SECTOR_A"
    assert ranked[0]["ranking_source"] == "OFFICIAL_SECTOR_INDEX"
    assert ranked[0]["relative_composite_pct"] > ranked[1]["relative_composite_pct"]
    assert ranked[0]["rrg_quadrant"] in {"LEADING", "WEAKENING", "IMPROVING", "LAGGING"}
    assert ranked[0]["rs_rank"] == 1
    assert ranked[0]["sector_score"] is not None


def test_normalize_nselib_historical_sector_index_ohlcv():
    from app.data.nse_sector_index_history import normalize_index_history
    rows = normalize_index_history(FakeFrame([
        {"Index Date": "27-Nov-2026", "Open Index Value": "100", "High Index Value": "105",
         "Low Index Value": "99", "Closing Index Value": "104", "Volume": "1000",
         "Turnover (Rs. Cr.)": "25"},
    ]))
    assert rows == [{"date": "2026-11-27", "open": 100.0, "high": 105.0, "low": 99.0,
                     "close": 104.0, "volume": 1000, "turnover": 250000000.0}]


def test_sector_index_history_sync_uses_nselib_and_persists_sql(monkeypatch):
    import sys
    from types import SimpleNamespace
    from sqlalchemy import create_engine, select
    from app.data.benchmark_data import metadata as benchmark_metadata, index_ohlcv, market_indices
    from app.data.nse_sector_index_history import sync_sector_index_history

    class FakeCapitalMarket:
        def index_data(self, index, from_date, to_date):
            assert index == "Nifty Bank"
            return FakeFrame([{"Index Date": "27-Nov-2026", "Open Index Value": 100,
                               "High Index Value": 105, "Low Index Value": 99,
                               "Closing Index Value": 104}])

    class FakeIndices:
        def index_list(self, index_category):
            assert index_category == "SectoralIndices"
            return ["Nifty Bank"]

    monkeypatch.setitem(sys.modules, "nselib", SimpleNamespace(
        capital_market=FakeCapitalMarket(), indices=FakeIndices()))
    engine = create_engine("sqlite:///:memory:")
    benchmark_metadata.create_all(engine)
    result = sync_sector_index_history(from_date=date(2026, 1, 1), to_date=date(2026, 11, 27), engine=engine)
    assert result["indices_imported"] == 1
    with engine.connect() as conn:
        assert conn.execute(select(market_indices.c.index_name)).scalar_one() == "Nifty Bank"
        assert conn.execute(select(index_ohlcv.c.close)).scalar_one() == 104


def test_long_nse_index_code_is_supported_consistently():
    from app.data.nse_universe_sync import _index_code as universe_index_code
    from app.data.nse_sector_index_history import _index_code as history_index_code

    name = "Nifty MidSmall Financial Services"
    expected = "NIFTY_MIDSMALL_FINANCIAL_SERVICES"
    assert len(expected) > 32
    assert universe_index_code(name, "SectoralIndices") == expected
    assert history_index_code(name) == expected


def test_fetch_nselib_constituents_skips_indices_without_constituent_urls(monkeypatch):
    import sys
    from types import SimpleNamespace
    from app.data.nse_universe_sync import fetch_nselib_constituents

    class FakeConfig:
        index_constituent_list_urls = {"Nifty 50": "https://example.test/nifty50.csv"}

    class FakeIndexData:
        def get_class(self, category):
            return FakeConfig()

    class FakeIndices:
        index_data = FakeIndexData()

        def index_list(self, index_category):
            return ["Nifty 50", "India Vix"]

        def constituent_stock_list(self, index_category, index_name):
            assert index_name == "Nifty 50"
            return FakeFrame([{"Company Name": "ABC Ltd", "Industry": "Banks", "Symbol": "ABC",
                               "Series": "EQ", "ISIN Code": "INE123456789"}])

    monkeypatch.setitem(sys.modules, "nselib", SimpleNamespace(indices=FakeIndices()))
    rows, errors = fetch_nselib_constituents(["BroadMarketIndices"])
    assert not errors
    assert [row["symbol"] for row in rows] == ["ABC"]


def test_fetch_nselib_constituents_retries_transient_csv_parser_error(monkeypatch):
    import sys
    from types import SimpleNamespace
    import pandas as pd
    from app.data.nse_universe_sync import fetch_nselib_constituents

    class FakeIndices:
        calls = 0

        def index_list(self, index_category):
            return ["Nifty Bank"]

        def constituent_stock_list(self, index_category, index_name):
            self.calls += 1
            if self.calls == 1:
                raise pd.errors.ParserError("transient malformed CSV response")
            return FakeFrame([{"Company Name": "ABC Ltd", "Industry": "Banks", "Symbol": "ABC",
                               "Series": "EQ", "ISIN Code": "INE123456789"}])

    fake_indices = FakeIndices()
    monkeypatch.setitem(sys.modules, "nselib", SimpleNamespace(indices=fake_indices))
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    rows, errors = fetch_nselib_constituents(["SectoralIndices"])
    assert not errors
    assert fake_indices.calls == 2
    assert [row["symbol"] for row in rows] == ["ABC"]
