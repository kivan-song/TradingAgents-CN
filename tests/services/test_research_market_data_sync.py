from app.services.historical_data_service import HistoricalDataService
from app.services.quant_research.research_market_data_sync_service import ResearchMarketDataSyncService
import pytest
import pandas as pd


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
