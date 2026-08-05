import pytest


@pytest.mark.asyncio
async def test_scheduler_job_skips_when_no_trading_day_is_available():
    from app.worker.research_market_data_sync import run_research_market_data_sync

    class Service:
        async def pending_trading_days(self, _latest):
            return []

    assert await run_research_market_data_sync(service=Service(), latest_trading_day="2026-08-04") == {"status": "skipped"}


@pytest.mark.asyncio
async def test_scheduler_job_reports_each_trade_date_progress():
    from app.worker.research_market_data_sync import run_research_market_data_sync

    class Service:
        async def pending_trading_days(self, _latest): return ["2026-08-04"]
        async def run_day(self, _day, progress_callback=None): return {"quotes": 1}

    events = []
    await run_research_market_data_sync(service=Service(), latest_trading_day="2026-08-04", progress_callback=lambda stage, done, total, item: events.append((stage, done, total, item)))
    assert events == [("研究数据同步", 1, 1, "2026-08-04")]
