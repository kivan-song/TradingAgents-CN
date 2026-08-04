import asyncio
from datetime import date

from fastapi import BackgroundTasks

from app.models.quant_research import (
    HistoricalQuoteSyncRequest,
    HistoricalValuationSyncRequest,
    SnapshotPreviewRequest,
)
from app.routers.quant_research import (
    get_data_status,
    get_strategy,
    preview_candidates,
    start_historical_quote_sync,
    start_historical_valuation_sync,
)


def test_strategy_endpoint_returns_default_strategy_for_authenticated_user():
    response = asyncio.run(get_strategy({"id": "user-1"}))

    assert response["success"] is True
    assert response["data"]["id"] == "a_share_quality_value_momentum_v1"


def test_data_status_endpoint_returns_service_status(monkeypatch):
    async def fake_status(self):
        return {"ready": True, "daily_quotes_count": 1_000}

    monkeypatch.setattr(
        "app.routers.quant_research.DataSnapshotService.get_data_status", fake_status
    )

    response = asyncio.run(get_data_status({"id": "user-1"}))

    assert response["success"] is True
    assert response["data"] == {"ready": True, "daily_quotes_count": 1_000}


def test_preview_endpoint_returns_research_candidates(monkeypatch):
    async def fake_preview(self, signal_date):
        return {"signal_date": signal_date.isoformat(), "candidates": [{"code": "600000"}]}

    monkeypatch.setattr(
        "app.routers.quant_research.ResearchService.preview_candidates", fake_preview
    )

    response = asyncio.run(
        preview_candidates(SnapshotPreviewRequest(signal_date=date(2024, 3, 1)), {"id": "user-1"})
    )

    assert response["data"]["candidates"] == [{"code": "600000"}]


def test_valuation_sync_endpoint_queues_a_selected_history_range(monkeypatch):
    class FakeTaskService:
        async def create_task(self, kind, user_id, start_date, end_date):
            return {"id": "task-valuation", "kind": kind, "status": "queued"}

    monkeypatch.setattr("app.routers.quant_research.ResearchSyncTaskService", FakeTaskService)
    tasks = BackgroundTasks()

    response = asyncio.run(
        start_historical_valuation_sync(
            HistoricalValuationSyncRequest(
                start_date=date(2024, 1, 1), end_date=date(2024, 6, 28)
            ),
            tasks,
            {"id": "user-1"},
        )
    )

    assert response["data"] == {
        "task_id": "task-valuation", "kind": "historical_valuations", "status": "queued"
    }
    assert len(tasks.tasks) == 1


def test_quote_sync_endpoint_queues_tushare_daily_history(monkeypatch):
    class FakeTaskService:
        async def create_task(self, kind, user_id, start_date, end_date):
            return {"id": "task-quotes", "kind": kind, "status": "queued"}

    monkeypatch.setattr("app.routers.quant_research.ResearchSyncTaskService", FakeTaskService)
    tasks = BackgroundTasks()

    response = asyncio.run(
        start_historical_quote_sync(
            HistoricalQuoteSyncRequest(
                start_date=date(2024, 1, 1), end_date=date(2024, 6, 28)
            ),
            tasks,
            {"id": "user-1"},
        )
    )

    assert response["data"] == {
        "task_id": "task-quotes", "kind": "historical_quotes", "status": "queued"
    }
    assert len(tasks.tasks) == 1
