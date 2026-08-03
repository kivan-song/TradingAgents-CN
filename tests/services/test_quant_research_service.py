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
