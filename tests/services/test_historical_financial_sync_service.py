import asyncio

from app.services.quant_research.historical_financial_sync_service import (
    HistoricalFinancialSyncService,
)


class FakeTasks:
    def __init__(self, task):
        self.task = task
        self.progress = []
        self.completed = None

    async def get_task_by_id(self, task_id):
        return self.task if task_id == self.task["id"] else None

    async def start_task(self, task_id):
        self.task["status"] = "running"
        return self.task

    async def update_progress(self, task_id, processed_count, total_count, message, metadata=None):
        self.progress.append((processed_count, total_count, message))
        self.task["metadata"] = metadata
        return self.task

    async def complete_task(self, task_id, message):
        self.completed = message
        self.task["status"] = "completed"
        return self.task


class Provider:
    async def get_financial_data_by_period(self, symbol, start_period, end_period):
        assert start_period == "20210101"
        assert end_period == "20260731"
        return [{"report_period": "20210331", "ann_date": "20210430"}]


class Financials:
    def __init__(self):
        self.saved = []

    async def save_financial_data(self, symbol, data, data_source, **kwargs):
        self.saved.append((symbol, data, data_source, kwargs))
        return 1


def test_historical_financial_sync_processes_a_bounded_batch_concurrently():
    class ConcurrentProvider:
        def __init__(self):
            self.active = 0
            self.max_active = 0

        async def get_financial_data_by_period(self, symbol, start_period, end_period, request_limiter=None):
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            await asyncio.sleep(0.01)
            self.active -= 1
            return [{"report_period": "20210331", "ann_date": "20210430"}]

    task = {
        "id": "task-concurrent",
        "status": "queued",
        "metadata": {
            "symbols": ["000001", "000002", "000003", "000004"],
            "next_symbol_index": 0,
            "saved_records": 0,
            "failed_symbols": [],
        },
        "start_date": "2021-08-13",
        "end_date": "2026-07-31",
    }
    provider = ConcurrentProvider()
    service = HistoricalFinancialSyncService(
        task_service=FakeTasks(task),
        provider=provider,
        financial_service=Financials(),
        concurrency=2,
        requests_per_minute=1_000,
    )

    asyncio.run(service.run("task-concurrent"))

    assert provider.max_active == 2
    assert task["metadata"]["next_symbol_index"] == 4


def test_historical_financial_sync_saves_all_symbols_and_persists_cursor():
    task = {
        "id": "task-1",
        "status": "queued",
        "metadata": {
            "symbols": ["000001", "000002"],
            "next_symbol_index": 0,
            "saved_records": 0,
            "failed_symbols": [],
        },
        "start_date": "2021-08-13",
        "end_date": "2026-07-31",
    }
    tasks = FakeTasks(task)
    financials = Financials()
    service = HistoricalFinancialSyncService(
        task_service=tasks, provider=Provider(), financial_service=financials
    )

    asyncio.run(service.run("task-1"))

    assert [item[0] for item in financials.saved] == ["000001", "000002"]
    assert task["metadata"]["next_symbol_index"] == 2
    assert task["metadata"]["saved_records"] == 2
    assert tasks.progress[-1][:2] == (2, 2)
    assert task["status"] == "completed"


def test_historical_financial_sync_resumes_from_persisted_symbol_cursor():
    task = {
        "id": "task-2",
        "status": "running",
        "metadata": {
            "symbols": ["000001", "000002"],
            "next_symbol_index": 1,
            "saved_records": 3,
            "failed_symbols": [],
        },
        "start_date": "2021-08-13",
        "end_date": "2026-07-31",
    }
    financials = Financials()
    service = HistoricalFinancialSyncService(
        task_service=FakeTasks(task), provider=Provider(), financial_service=financials
    )

    asyncio.run(service.run("task-2"))

    assert [item[0] for item in financials.saved] == ["000002"]
