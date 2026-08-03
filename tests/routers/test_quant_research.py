import asyncio

from app.routers.quant_research import get_data_status, get_strategy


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
