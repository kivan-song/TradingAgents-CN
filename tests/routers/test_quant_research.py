import asyncio
from datetime import date

from app.models.quant_research import SnapshotPreviewRequest
from app.routers.quant_research import (
    get_data_status,
    get_strategy,
    preview_candidates,
    router,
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


def test_router_does_not_expose_legacy_two_step_research_sync_endpoints():
    paths = {route.path for route in router.routes}

    assert "/quant-research/historical-quotes/sync" not in paths
    assert "/quant-research/historical-valuations/sync" not in paths
    assert not any("/quant-research/sync-tasks" in path for path in paths)
