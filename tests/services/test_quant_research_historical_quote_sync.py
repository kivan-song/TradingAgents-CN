import asyncio

from app.services.quant_research.historical_quote_sync_service import HistoricalQuoteSyncService


class FakeTushareService:
    async def sync_historical_data(self, **kwargs):
        await kwargs["progress_callback"](1, 2, "正在同步 600000 (1/2)")
        await kwargs["progress_callback"](2, 2, "正在同步 000001 (2/2)")
        return {"success_count": 2}


def test_quote_sync_forwards_stock_progress_from_tushare_service():
    updates = []

    async def get_service():
        return FakeTushareService()

    async def record_update(done, total, message):
        updates.append((done, total, message))

    result = asyncio.run(
        HistoricalQuoteSyncService(get_service=get_service).sync(
            "2024-01-01", "2024-06-28", progress_callback=record_update
        )
    )

    assert result == {"success_count": 2}
    assert [update[:2] for update in updates] == [(1, 2), (2, 2)]
