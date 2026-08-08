import pytest
from datetime import datetime
from zoneinfo import ZoneInfo


@pytest.mark.asyncio
async def test_scheduler_job_skips_when_no_trading_day_is_available():
    from app.worker.research_market_data_sync import run_research_market_data_sync

    class Service:
        async def get_state(self): return {"initialized": True}
        async def pending_trading_days(self, _latest):
            return []

    assert await run_research_market_data_sync(service=Service(), latest_trading_day="2026-08-04") == {"status": "skipped"}


@pytest.mark.asyncio
async def test_scheduler_job_reports_each_trade_date_progress():
    from app.worker.research_market_data_sync import run_research_market_data_sync

    class Service:
        async def get_state(self): return {"initialized": True}
        async def pending_trading_days(self, _latest): return ["2026-08-04"]
        async def run_day(self, _day, progress_callback=None, advance_watermark=True): return {"quotes": 1}

    events = []
    await run_research_market_data_sync(service=Service(), latest_trading_day="2026-08-04", progress_callback=lambda stage, done, total, item: events.append((stage, done, total, item)))
    assert events == [("研究数据同步", 1, 1, "2026-08-04")]


@pytest.mark.asyncio
async def test_manual_run_before_publication_uses_the_previous_calendar_date():
    from app.worker.research_market_data_sync import run_research_market_data_sync

    captured = []

    class Service:
        async def get_state(self): return {"initialized": True}
        async def pending_trading_days(self, latest):
            captured.append(latest)
            return []

    result = await run_research_market_data_sync(
        service=Service(), now=datetime(2026, 8, 5, 14, 58, tzinfo=ZoneInfo("Asia/Shanghai"))
    )

    assert result == {"status": "skipped"}
    assert captured == ["2026-08-04"]


@pytest.mark.asyncio
async def test_initialization_marks_complete_only_after_every_trade_date_succeeds():
    from app.worker.research_market_data_sync import run_research_market_data_sync

    events = []

    class Service:
        async def get_state(self):
            return {"initialized": False}

        async def pending_trading_days(self, _latest):
            return ["2026-08-04", "2026-08-03"]

        async def run_day(self, day, progress_callback=None, advance_watermark=True):
            events.append(("day", day, advance_watermark))
            return {"quotes": 1}

        async def advance_initialization_cursor(self, next_end_date):
            events.append(("cursor", next_end_date))

        async def complete_initialization(self):
            events.append(("complete",))

    result = await run_research_market_data_sync(service=Service(), latest_trading_day="2026-08-04")

    assert result["status"] == "success"
    assert events == [
        ("day", "2026-08-04", False), ("cursor", "2026-08-03"),
        ("day", "2026-08-03", False), ("cursor", None), ("complete",),
    ]


@pytest.mark.asyncio
async def test_scheduler_finishes_initialization_after_a_restart_in_finalization_window():
    from app.worker.research_market_data_sync import run_research_market_data_sync

    events = []

    class Service:
        async def pending_trading_days(self, _latest):
            return []

        async def get_state(self):
            return {
                "initialized": False,
                "initialization_start_date": "2021-08-04",
                "initialization_next_end_date": None,
            }

        async def complete_initialization(self):
            events.append("complete")

    result = await run_research_market_data_sync(service=Service(), latest_trading_day="2026-08-04")

    assert result == {"status": "success", "days": 0, "results": []}
    assert events == ["complete"]
