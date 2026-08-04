import asyncio
from datetime import date

from fastapi import BackgroundTasks, HTTPException

from app.models.quant_research import HistoricalQuoteSyncRequest
from app.routers.quant_research import get_sync_task, start_historical_quote_sync


class FakeTaskService:
    async def create_task(self, kind, user_id, start_date, end_date):
        return {"id": "task-1", "kind": kind, "status": "queued", "user_id": user_id}

    async def get_task(self, task_id, user_id):
        if task_id == "task-1" and user_id == "user-1":
            return {"id": task_id, "user_id": user_id, "status": "running", "progress": 50}
        return None


def test_start_quote_sync_returns_task_identifier(monkeypatch):
    monkeypatch.setattr("app.routers.quant_research.ResearchSyncTaskService", FakeTaskService)

    response = asyncio.run(
        start_historical_quote_sync(
            HistoricalQuoteSyncRequest(start_date=date(2024, 1, 1), end_date=date(2024, 6, 28)),
            BackgroundTasks(),
            {"id": "user-1"},
        )
    )

    assert response["data"] == {
        "task_id": "task-1", "kind": "historical_quotes", "status": "queued"
    }


def test_task_lookup_rejects_another_users_task(monkeypatch):
    monkeypatch.setattr("app.routers.quant_research.ResearchSyncTaskService", FakeTaskService)

    try:
        asyncio.run(get_sync_task("task-1", {"id": "user-2"}))
    except HTTPException as error:
        assert error.status_code == 404
    else:
        raise AssertionError("Expected task lookup to reject another user")


def test_quote_runner_fails_when_no_daily_records_were_saved(monkeypatch):
    from app.routers.quant_research import run_quote_sync

    events = []

    class FakeTasks:
        async def start_task(self, _task_id): events.append("started")
        async def update_progress(self, *_args): pass
        async def complete_task(self, _task_id, message): events.append(("completed", message))
        async def fail_task(self, _task_id, message): events.append(("failed", message))

    class FakeQuotes:
        async def sync(self, *_args): return {"success_count": 0, "error_count": 70, "total_records": 0}

    monkeypatch.setattr("app.routers.quant_research.ResearchSyncTaskService", FakeTasks)
    monkeypatch.setattr("app.routers.quant_research.HistoricalQuoteSyncService", FakeQuotes)

    asyncio.run(run_quote_sync("task-1", "2024-01-01", "2024-06-28"))

    assert events[-1] == ("failed", "历史日线未保存任何记录，请检查数据源或日期范围")
