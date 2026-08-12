from app.services.quant_research.factor_service import FactorService
from app.services.quant_research.strategy_registry import StrategyRegistry


def test_registry_exposes_the_four_supported_developer_strategies():
    registry = StrategyRegistry()

    assert [item["id"] for item in registry.list()] == [
        "a_share_equal_weight_v1",
        "a_share_quality_value_momentum_v1",
        "a_share_quality_value_robust_trend_v2",
        "a_share_defensive_multifactor_v3",
    ]
    assert registry.get("a_share_quality_value_robust_trend_v2")["top_n"] == 30


def test_registry_defines_fixed_defensive_v3_constraints():
    strategy = StrategyRegistry().get("a_share_defensive_multifactor_v3")

    assert strategy["top_n"] == 10
    assert strategy["initial_cash"] == 100_000
    assert strategy["frequencies"] == ["weekly"]
    assert strategy["factors"] == {
        "quality": 0.30,
        "robust_trend": 0.30,
        "low_volatility": 0.25,
        "value": 0.15,
        "short_term_heat": "exclude_top_5_percent",
    }
    assert strategy["portfolio_constraints"] == {
        "entry_rank": 10,
        "hold_rank": 15,
        "max_replacements": 3,
        "max_stock_weight": 0.12,
        "max_industry_weight": 0.30,
        "weighting": "inverse_volatility_60d",
    }


def test_robust_trend_excludes_top_five_percent_short_term_heat_before_ranking():
    securities = [
        {
            "code": "000001",
            "roe": 20,
            "operating_cashflow_to_net_income": 1.2,
            "pe": 10,
            "pb": 1,
            "robust_trend_return": 20,
            "return_60d": 25,
            "volatility_60d": 0.1,
            "return_10d": 50,
            "ma20_deviation": 50,
        },
        {
            "code": "000002",
            "roe": 10,
            "operating_cashflow_to_net_income": 1.0,
            "pe": 12,
            "pb": 1.2,
            "robust_trend_return": 18,
            "return_60d": 22,
            "volatility_60d": 0.12,
            "return_10d": 2,
            "ma20_deviation": 1,
        },
    ]

    ranked = FactorService().score(
        securities, strategy_id="a_share_quality_value_robust_trend_v2"
    )

    assert [item["code"] for item in ranked] == ["000002"]
    assert ranked[0]["short_term_heat_excluded"] is False
