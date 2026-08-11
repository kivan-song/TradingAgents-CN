from app.services.historical_data_service import HistoricalDataService
from app.services.quant_research.research_market_data_sync_service import ResearchMarketDataSyncService
import pytest
import pandas as pd
import app.services.historical_data_service as historical_data_module


def test_research_daily_document_preserves_raw_prices_and_derives_qfq_prices():
    document = HistoricalDataService.build_research_daily_document(
        "000001",
        {"trade_date": "2026-08-03", "open": 10, "high": 12, "low": 9, "close": 11, "adj_factor": 2},
        latest_adj_factor=4,
    )

    assert document["raw_close"] == 11.0
    assert document["adj_factor"] == 2.0
    assert document["qfq_close"] == 5.5
    assert document["open"] == document["raw_open"]


def test_research_daily_document_marks_tushare_daily_source_and_period():
    document = HistoricalDataService.build_research_daily_document(
        "000001", {"trade_date": "2026-08-03", "open": 10, "high": 12, "low": 9, "close": 11, "adj_factor": 2}, 2,
    )
    assert document["data_source"] == "tushare"
    assert document["period"] == "daily"


def test_research_daily_document_records_update_time_for_version_verification():
    document = HistoricalDataService.build_research_daily_document(
        "000001", {"trade_date": "2026-08-03", "open": 10, "high": 12, "low": 9, "close": 11, "adj_factor": 2}, 2,
    )

    assert document["updated_at"].tzinfo is not None


def test_research_daily_document_normalizes_tushare_compact_trade_date():
    document = HistoricalDataService.build_research_daily_document(
        "000001", {"trade_date": "20210809", "open": 10, "high": 12, "low": 9, "close": 11, "adj_factor": 2}, 2,
    )

    assert document["trade_date"] == "2021-08-09"


@pytest.mark.asyncio
async def test_historical_service_uses_the_configured_research_database(monkeypatch):
    class Collection:
        async def create_index(self, *_args, **_kwargs):
            return None

    class Database:
        stock_daily_quotes = Collection()

    def wrong_database():
        raise AssertionError("legacy database alias must not be used")

    monkeypatch.setattr(historical_data_module, "get_database", wrong_database, raising=False)
    monkeypatch.setattr(historical_data_module, "get_mongo_db", lambda: Database(), raising=False)
    service = HistoricalDataService()

    await service.initialize()

    assert isinstance(service.db, Database)


@pytest.mark.asyncio
async def test_save_research_daily_documents_uses_upsert_operations():
    class Collection:
        async def bulk_write(self, operations, ordered):
            assert ordered is False
            assert len(operations) == 1
            return type("Result", (), {"upserted_count": 1, "modified_count": 0})()

    service = HistoricalDataService()
    service.collection = Collection()
    saved = await service.save_research_daily_documents([{"symbol": "000001", "trade_date": "2026-08-04", "period": "daily", "data_source": "tushare"}])
    assert saved == 1


@pytest.mark.asyncio
async def test_sync_symbol_day_fetches_builds_and_saves_research_quote():
    class Provider:
        async def get_research_daily_data(self, *_args):
            return pd.DataFrame({"trade_date": ["20260804"], "open": [10], "high": [12], "low": [9], "close": [11], "adj_factor": [2]})

        async def get_latest_adj_factor(self, _symbol):
            return 4

    class History:
        async def save_research_daily_documents(self, docs):
            assert docs[0]["qfq_close"] == 5.5
            return 1

    service = ResearchMarketDataSyncService(provider=Provider(), historical_service=History())
    assert await service.sync_symbol_day("000001", "2026-08-04") == 1


@pytest.mark.asyncio
async def test_active_a_share_symbols_returns_codes_from_stock_basics():
    class Cursor:
        def __init__(self): self.rows = [{"code": "000001"}, {"code": "600000"}]
        def __aiter__(self):
            async def iterate():
                for row in self.rows: yield row
            return iterate()

    class Basics:
        def find(self, *_args): return Cursor()

    service = ResearchMarketDataSyncService(database={"stock_basic_info": Basics()})
    assert await service.active_a_share_symbols() == ["000001", "600000"]


@pytest.mark.asyncio
async def test_sync_quotes_for_day_reports_progress_for_each_symbol():
    events = []
    service = ResearchMarketDataSyncService(provider=object())
    service.active_a_share_symbols = _async_value(["000001", "600000"])
    service.sync_symbol_day = lambda symbol, _day: events.append(symbol) or _async_value(1)()
    progress = []
    saved = await service.sync_quotes_for_day("2026-08-04", lambda done, total, item: progress.append((done, total, item)))
    assert saved == 2
    assert progress == [(1, 2, "000001"), (2, 2, "600000")]


@pytest.mark.asyncio
async def test_sync_valuations_for_day_uses_the_same_trade_date_range():
    captured = {}

    class Valuations:
        async def sync(self, start_date, end_date):
            captured.update(start=start_date, end=end_date)
            return {"updated_quotes": 2}

    service = ResearchMarketDataSyncService(valuation_service=Valuations())
    assert await service.sync_valuations_for_day("2026-08-04") == 2
    assert captured == {"start": "2026-08-04", "end": "2026-08-04"}


@pytest.mark.asyncio
async def test_run_day_syncs_quotes_before_valuations_and_advances_state():
    events = []
    service = ResearchMarketDataSyncService()
    service.sync_quotes_for_day = lambda day, _progress: events.append(("quotes", day)) or _async_value(3)()
    service.sync_valuations_for_day = lambda day: events.append(("valuations", day)) or _async_value(2)()
    service.validate_day_callback = lambda _day: True
    service.get_state = _async_value({})
    service.save_state = lambda state: events.append(("state", state["last_successful_trade_date"])) or _async_none()
    await service.run_day("2026-08-04")
    assert events == [("quotes", "2026-08-04"), ("valuations", "2026-08-04"), ("state", "2026-08-04")]


@pytest.mark.asyncio
async def test_validate_trade_date_persists_failed_validation_for_invalid_ohlc():
    updated = []

    class Cursor:
        async def to_list(self, _length):
            return [{
                "symbol": "000001", "raw_open": 10, "raw_high": 9,
                "raw_low": 8, "raw_close": 10, "adj_factor": 1,
                "qfq_open": 10, "qfq_high": 9, "qfq_low": 8, "qfq_close": 10,
                "pe": 10, "pb": 1,
            }]

    class Quotes:
        def find(self, _query, _projection):
            return Cursor()

        async def update_many(self, query, update):
            updated.append((query, update))

    validation = await ResearchMarketDataSyncService(
        database={"stock_daily_quotes": Quotes()}
    ).validate_trade_date("2026-08-04")

    assert validation["valid"] is False
    assert "invalid OHLC bounds" in validation["errors"][0]
    assert updated[0][1]["$set"]["validation"]["status"] == "failed"


def test_pending_dates_rechecks_last_successful_day_before_incremental_days():
    service = ResearchMarketDataSyncService()
    assert service.build_pending_dates("2026-08-01", ["2026-08-04"]) == ["2026-08-01", "2026-08-04"]


def test_initialization_range_is_five_years_before_latest_trading_day():
    assert ResearchMarketDataSyncService.initialization_range("2026-08-04") == ("2021-08-04", "2026-08-04")


def test_default_sync_state_is_uninitialized_and_has_no_watermark():
    assert ResearchMarketDataSyncService.default_state() == {
        "initialized": False,
        "last_successful_trade_date": None,
        "last_validation_at": None,
        "failure_summary": None,
        "initialization_start_date": None,
        "initialization_target_date": None,
        "initialization_next_end_date": None,
    }


@pytest.mark.asyncio
async def test_get_state_returns_default_when_no_database_state_exists():
    class Collection:
        async def find_one(self, _query):
            return None

    service = ResearchMarketDataSyncService(database={"research_market_data_sync_state": Collection()})
    assert await service.get_state() == ResearchMarketDataSyncService.default_state()


@pytest.mark.asyncio
async def test_save_state_upserts_the_system_watermark():
    captured = {}

    class Collection:
        async def update_one(self, query, update, upsert):
            captured.update(query=query, update=update, upsert=upsert)

    service = ResearchMarketDataSyncService(database={"research_market_data_sync_state": Collection()})
    await service.save_state({"initialized": True, "last_successful_trade_date": "2026-08-04"})
    assert captured["query"] == {"_id": "research_market_data"}
    assert captured["update"]["$set"]["last_successful_trade_date"] == "2026-08-04"
    assert captured["upsert"] is True


def test_research_daily_frame_joins_raw_daily_prices_to_adjustment_factors():
    from tradingagents.dataflows.providers.china.tushare import TushareProvider

    daily = pd.DataFrame({"trade_date": ["20260804"], "open": [10], "high": [12], "low": [9], "close": [11]})
    factors = pd.DataFrame({"trade_date": ["20260804"], "adj_factor": [2]})
    frame = TushareProvider.merge_research_daily_data(daily, factors)
    assert frame.loc[0, "close"] == 11
    assert frame.loc[0, "adj_factor"] == 2


@pytest.mark.asyncio
async def test_tushare_provider_fetches_raw_daily_prices_and_adjustment_factors():
    from types import SimpleNamespace
    from tradingagents.dataflows.providers.china.tushare import TushareProvider

    provider = object.__new__(TushareProvider)
    provider.api = SimpleNamespace(
        daily=lambda **_kwargs: pd.DataFrame({"trade_date": ["20260804"], "close": [11]}),
        adj_factor=lambda **_kwargs: pd.DataFrame({"trade_date": ["20260804"], "adj_factor": [2]}),
    )
    provider.is_available = lambda: True
    provider._normalize_ts_code = lambda symbol: f"{symbol}.SZ"
    provider._format_date = lambda value: value.replace("-", "")

    result = await provider.get_research_daily_data("000001", "2026-08-04", "2026-08-04")
    assert result.to_dict("records") == [{"trade_date": "20260804", "close": 11, "adj_factor": 2}]


@pytest.mark.asyncio
async def test_tushare_provider_fetches_all_symbols_for_one_trade_date_in_two_requests():
    from types import SimpleNamespace
    from tradingagents.dataflows.providers.china.tushare import TushareProvider

    calls = []
    provider = object.__new__(TushareProvider)
    provider.api = SimpleNamespace(
        daily=lambda **kwargs: calls.append(("daily", kwargs)) or pd.DataFrame({
            "ts_code": ["000001.SZ", "600000.SH"], "trade_date": ["20260804", "20260804"], "close": [10, 20],
        }),
        adj_factor=lambda **kwargs: calls.append(("adj_factor", kwargs)) or pd.DataFrame({
            "ts_code": ["000001.SZ", "600000.SH"], "trade_date": ["20260804", "20260804"], "adj_factor": [2, 3],
        }),
    )
    provider.is_available = lambda: True
    provider._format_date = lambda value: value.replace("-", "")

    result = await provider.get_research_daily_data_for_trade_date("2026-08-04")

    assert calls == [
        ("daily", {"trade_date": "20260804"}),
        ("adj_factor", {"trade_date": "20260804"}),
    ]
    assert result.to_dict("records") == [
        {"ts_code": "000001.SZ", "trade_date": "20260804", "close": 10, "adj_factor": 2},
        {"ts_code": "600000.SH", "trade_date": "20260804", "close": 20, "adj_factor": 3},
    ]


@pytest.mark.asyncio
async def test_sync_quotes_for_day_uses_one_batched_provider_request():
    saved = []

    class Provider:
        async def get_research_daily_data_for_trade_date(self, _trade_date):
            return pd.DataFrame({
                "ts_code": ["000001.SZ", "600000.SH"], "trade_date": ["20260804", "20260804"],
                "open": [10, 20], "high": [12, 22], "low": [9, 19], "close": [11, 21], "adj_factor": [2, 3],
            })

    class History:
        async def save_research_daily_documents(self, documents):
            saved.extend(documents)
            return len(documents)

    service = ResearchMarketDataSyncService(provider=Provider(), historical_service=History())
    service.active_a_share_symbols = _async_value(["000001", "600000"])
    service.latest_factor_by_symbol = {"000001": 4.0, "600000": 3.0}
    service.sync_symbol_day = lambda *_args: (_ for _ in ()).throw(AssertionError("per-symbol sync must not run"))

    assert await service.sync_quotes_for_day("2026-08-04") == 2
    assert [document["symbol"] for document in saved] == ["000001", "600000"]
    assert saved[0]["qfq_close"] == 5.5


@pytest.mark.asyncio
async def test_tushare_provider_uses_latest_adjustment_factor_as_qfq_base():
    from types import SimpleNamespace
    from tradingagents.dataflows.providers.china.tushare import TushareProvider

    provider = object.__new__(TushareProvider)
    provider.api = SimpleNamespace(
        adj_factor=lambda **_kwargs: pd.DataFrame({"trade_date": ["20260803", "20260804"], "adj_factor": [2, 4]}),
    )
    provider.is_available = lambda: True
    provider._normalize_ts_code = lambda symbol: f"{symbol}.SZ"

    assert await provider.get_latest_adj_factor("000001") == 4


@pytest.mark.asyncio
async def test_tushare_provider_returns_only_open_trading_days():
    from types import SimpleNamespace
    from tradingagents.dataflows.providers.china.tushare import TushareProvider

    provider = object.__new__(TushareProvider)
    provider.api = SimpleNamespace(trade_cal=lambda **_kwargs: pd.DataFrame({
        "cal_date": ["20260801", "20260803"], "is_open": [0, 1],
    }))
    provider.is_available = lambda: True
    provider._format_date = lambda value: value.replace("-", "")

    assert await provider.get_open_trading_days("2026-08-01", "2026-08-03") == ["2026-08-03"]


@pytest.mark.asyncio
async def test_sync_service_uses_five_year_range_before_initialization():
    class Provider:
        async def get_open_trading_days(self, start, end):
            assert (start, end) == ("2021-08-04", "2026-08-04")
            return ["2026-08-03", "2026-08-04"]

    class Collection:
        state = None

        async def find_one(self, _query):
            return self.state

        async def update_one(self, _query, update, upsert):
            assert upsert is True
            self.state = update["$set"]

    collection = Collection()
    service = ResearchMarketDataSyncService(database={"research_market_data_sync_state": collection}, provider=Provider())
    assert await service.pending_trading_days("2026-08-04") == ["2026-08-04", "2026-08-03"]
    assert collection.state["initialized"] is False
    assert collection.state["initialization_start_date"] == "2021-08-04"
    assert collection.state["initialization_target_date"] == "2026-08-04"
    assert collection.state["initialization_next_end_date"] == "2026-08-04"


@pytest.mark.asyncio
async def test_incremental_pending_days_come_only_from_the_trading_calendar():
    class Provider:
        async def get_open_trading_days(self, start, end):
            assert (start, end) == ("2026-08-07", "2026-08-09")
            return ["2026-08-07"]

    class Collection:
        async def find_one(self, _query):
            return {"initialized": True, "last_successful_trade_date": "2026-08-07"}

    service = ResearchMarketDataSyncService(
        database={"research_market_data_sync_state": Collection()}, provider=Provider()
    )

    assert await service.pending_trading_days("2026-08-09") == ["2026-08-07"]


@pytest.mark.asyncio
async def test_initialization_does_not_preload_adjustment_factors():
    class Provider:
        async def get_open_trading_days(self, _start, _end):
            return ["2026-08-03", "2026-08-04"]

    class Collection:
        state = None

        async def find_one(self, _query):
            return self.state

        async def update_one(self, _query, update, upsert):
            self.state = update["$set"]

    service = ResearchMarketDataSyncService(
        database={"research_market_data_sync_state": Collection()}, provider=Provider()
    )

    await service.pending_trading_days("2026-08-04")

    assert service.latest_factor_by_symbol == {}


@pytest.mark.asyncio
async def test_interrupted_initialization_recovers_qfq_base_from_persisted_newest_day():
    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def __aiter__(self):
            async def iterator():
                for row in self.rows:
                    yield row
            return iterator()

    class Quotes:
        def find(self, query, _projection):
            assert query["trade_date"] == "2026-08-04"
            return Cursor([{"symbol": "000001", "adj_factor": 4.0}])

    class State:
        async def find_one(self, _query):
            return {"initialized": False, "initialization_target_date": "2026-08-04"}

    service = ResearchMarketDataSyncService(
        database={"research_market_data_sync_state": State(), "stock_daily_quotes": Quotes()}
    )
    frame = pd.DataFrame({"ts_code": ["000001.SZ"], "adj_factor": [2.0]})

    await service.ensure_qfq_reference_factors("2026-08-03", frame)

    assert service.latest_factor_by_symbol == {"000001": 4.0}


@pytest.mark.asyncio
async def test_run_day_can_validate_without_advancing_incremental_watermark():
    saved = []
    service = ResearchMarketDataSyncService()
    service.sync_quotes_for_day = lambda _day, _progress: _async_value(1)()
    service.sync_valuations_for_day = lambda _day: _async_value(1)()
    service.validate_day_callback = lambda _day: True
    service.get_state = _async_value(ResearchMarketDataSyncService.default_state())
    service.save_state = lambda state: saved.append(state) or _async_none()

    await service.run_day("2026-08-04", advance_watermark=False)

    assert saved == []


@pytest.mark.asyncio
async def test_sync_day_advances_watermark_only_after_all_stages_succeed():
    events = []

    async def quotes(trade_date):
        events.append(("quotes", trade_date))

    async def valuations(trade_date):
        events.append(("valuations", trade_date))

    service = ResearchMarketDataSyncService(sync_quotes=quotes, sync_valuations=valuations, validate_day=lambda _day: True)
    service.get_state = _async_value({"initialized": False})
    service.save_state = lambda _state: _async_none()
    await service.sync_day("2026-08-04")
    assert events == [("quotes", "2026-08-04"), ("valuations", "2026-08-04")]


@pytest.mark.asyncio
async def test_sync_day_saves_successful_trade_date_after_validation():
    saved = []
    service = ResearchMarketDataSyncService(
        sync_quotes=lambda _day: _async_none(),
        sync_valuations=lambda _day: _async_none(),
        validate_day=lambda _day: True,
    )
    service.get_state = _async_value({"initialized": False})
    service.save_state = lambda state: saved.append(state) or _async_none()
    await service.sync_day("2026-08-04")
    assert saved == [{"initialized": True, "last_successful_trade_date": "2026-08-04"}]


@pytest.mark.asyncio
async def test_sync_day_does_not_advance_watermark_when_validation_fails():
    saved = []
    service = ResearchMarketDataSyncService(
        sync_quotes=lambda _day: _async_none(), sync_valuations=lambda _day: _async_none(), validate_day=lambda _day: False,
    )
    service.save_state = lambda state: saved.append(state) or _async_none()
    with pytest.raises(RuntimeError, match="validation failed"):
        await service.sync_day("2026-08-04")
    assert saved == []


async def _async_none():
    return None


def _async_value(value):
    async def resolve():
        return value
    return resolve
