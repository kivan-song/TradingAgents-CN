from app.services.quant_research.research_service import ResearchService


def test_research_service_exposes_fixed_a_share_multifactor_strategy():
    strategy = ResearchService().get_default_strategy()

    assert strategy["id"] == "a_share_quality_value_momentum_v1"
    assert strategy["top_n"] == 30
    assert strategy["initial_cash"] == 100_000
    assert strategy["frequencies"] == ["weekly", "monthly"]
