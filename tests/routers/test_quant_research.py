import asyncio

from app.routers.quant_research import get_strategy


def test_strategy_endpoint_returns_default_strategy_for_authenticated_user():
    response = asyncio.run(get_strategy({"id": "user-1"}))

    assert response["success"] is True
    assert response["data"]["id"] == "a_share_quality_value_momentum_v1"
