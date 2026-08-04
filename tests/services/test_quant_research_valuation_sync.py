import asyncio

from app.services.quant_research.valuation_sync_service import ValuationSyncService


def test_valuation_sync_normalizes_tushare_rows_and_skips_invalid_valuations():
    records = ValuationSyncService.build_valuation_records(
        "2024-06-28",
        [
            {"ts_code": "600000.SH", "pe": 8.2, "pb": 0.7},
            {"ts_code": "000001.SZ", "pe": None, "pb": 1.1},
            {"ts_code": "300001.SZ", "pe": 20.0, "pb": 2.0},
        ],
    )

    assert records == [
        {"symbol": "600000", "trade_date": "2024-06-28", "pe": 8.2, "pb": 0.7},
        {"symbol": "300001", "trade_date": "2024-06-28", "pe": 20.0, "pb": 2.0},
    ]


class FakeQuotes:
    def __init__(self):
        self.operations = []

    async def distinct(self, _field, _query):
        return ["2024-06-27", "2024-06-28"]

    async def bulk_write(self, operations, ordered=False):
        self.operations.extend(operations)
        return type("Result", (), {"modified_count": len(operations)})()


def test_valuation_sync_updates_existing_daily_quotes_for_each_requested_date():
    quotes = FakeQuotes()

    async def fake_fetch(trade_date):
        return [{"ts_code": "600000.SH", "pe": 8.2, "pb": 0.7}]

    result = asyncio.run(
        ValuationSyncService(
            {"stock_daily_quotes": quotes}, fetch_daily_basic=fake_fetch
        ).sync("2024-06-27", "2024-06-28")
    )

    assert result == {"trading_days": 2, "valuation_records": 2, "updated_quotes": 2}
    assert len(quotes.operations) == 2


def test_valuation_sync_reports_each_processed_trading_day():
    quotes = FakeQuotes()
    updates = []

    async def fake_fetch(_trade_date):
        return [{"ts_code": "600000.SH", "pe": 8.2, "pb": 0.7}]

    async def record_update(done, total, message):
        updates.append((done, total, message))

    asyncio.run(
        ValuationSyncService({"stock_daily_quotes": quotes}, fetch_daily_basic=fake_fetch).sync(
            "2024-06-27", "2024-06-28", progress_callback=record_update
        )
    )

    assert [update[:2] for update in updates] == [(1, 2), (2, 2)]


def test_valuation_sync_reports_that_no_daily_quotes_are_available():
    class EmptyQuotes(FakeQuotes):
        async def distinct(self, _field, _query):
            return []

    updates = []

    async def record_update(done, total, message):
        updates.append((done, total, message))

    asyncio.run(
        ValuationSyncService({"stock_daily_quotes": EmptyQuotes()}).sync(
            "2024-06-27", "2024-06-28", progress_callback=record_update
        )
    )

    assert updates == [(0, 0, "未找到历史日线，请先完成日线同步")]
