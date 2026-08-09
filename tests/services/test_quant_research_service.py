import asyncio
from datetime import date

from app.services.quant_research.research_service import ResearchService


def test_research_service_exposes_fixed_a_share_multifactor_strategy():
    strategy = ResearchService().get_default_strategy()

    assert strategy["id"] == "a_share_quality_value_momentum_v1"
    assert strategy["top_n"] == 30
    assert strategy["initial_cash"] == 100_000
    assert strategy["frequencies"] == ["weekly", "monthly"]


def test_research_service_previews_ranked_candidates_for_a_signal_date(monkeypatch):
    async def fake_load_snapshot(self, signal_date):
        return [
            {
                "code": "600000", "name": "浦发银行", "list_date": "1999-11-10",
                "suspended": False, "close": 10.0, "pe": 5.0, "pb": 0.5,
                "roe": 12.0, "operating_cashflow_to_net_income": 1.2,
                "return_20d": 10.0, "return_60d": 20.0,
            }
        ], {"missing_required_data": 2}

    monkeypatch.setattr(
        "app.services.quant_research.research_service.DataSnapshotService.load_snapshot",
        fake_load_snapshot,
    )

    preview = asyncio.run(ResearchService().preview_candidates(date(2024, 3, 1)))

    assert preview["signal_date"] == "2024-03-01"
    assert preview["statistics"]["snapshot_eligible"] == 1
    assert preview["statistics"]["snapshot_exclusions"] == {"missing_required_data": 2}
    assert preview["candidates"][0]["code"] == "600000"


def test_score_snapshot_ranks_all_eligible_securities_as_transitional():
    securities = [
        {
            "code": "600000", "pe": 20.0, "pb": 2.0, "roe": 10.0,
            "operating_cashflow_to_net_income": 1.0,
            "return_20d": 5.0, "return_60d": 10.0,
        },
        {
            "code": "600001", "pe": 10.0, "pb": 1.0, "roe": 20.0,
            "operating_cashflow_to_net_income": 2.0,
            "return_20d": 10.0, "return_60d": 20.0,
        },
    ]

    ranked = ResearchService().score_snapshot(securities)

    assert [security["code"] for security in ranked] == ["600001", "600000"]
    assert [security["rank"] for security in ranked] == [1, 2]
    assert {security["universe_mode"] for security in ranked} == {"transitional"}


def test_preview_candidates_keeps_the_default_top_thirty(monkeypatch):
    async def fake_load_snapshot(self, signal_date):
        return [
            {
                "code": f"600{index:03d}", "name": "示例证券",
                "list_date": "1999-11-10", "suspended": False,
                "close": 10.0, "pe": 10.0, "pb": 1.0, "roe": 10.0,
                "operating_cashflow_to_net_income": 1.0,
                "return_20d": 10.0, "return_60d": 10.0,
            }
            for index in range(31)
        ], {}

    monkeypatch.setattr(
        "app.services.quant_research.research_service.DataSnapshotService.load_snapshot",
        fake_load_snapshot,
    )

    preview = asyncio.run(ResearchService().preview_candidates(date(2024, 3, 1)))

    assert len(preview["candidates"]) == 30
