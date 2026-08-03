from app.services.quant_research.factor_service import FactorService


def test_factor_score_ranks_high_quality_low_valuation_positive_momentum_first():
    ranked = FactorService().score(
        [
            {
                "code": "600000",
                "roe": 20.0,
                "operating_cashflow_to_net_income": 1.2,
                "pe": 10.0,
                "pb": 1.0,
                "return_20d": 0.12,
                "return_60d": 0.25,
            },
            {
                "code": "600001",
                "roe": 5.0,
                "operating_cashflow_to_net_income": 0.5,
                "pe": 40.0,
                "pb": 6.0,
                "return_20d": -0.08,
                "return_60d": -0.16,
            },
        ]
    )

    assert [security["code"] for security in ranked] == ["600000", "600001"]
    assert ranked[0]["composite_score"] > ranked[1]["composite_score"]


def test_factor_score_excludes_non_positive_valuation_inputs():
    ranked = FactorService().score(
        [
            {
                "code": "600000",
                "roe": 20.0,
                "operating_cashflow_to_net_income": 1.2,
                "pe": 10.0,
                "pb": 1.0,
                "return_20d": 0.12,
                "return_60d": 0.25,
            },
            {
                "code": "600001",
                "roe": 20.0,
                "operating_cashflow_to_net_income": 1.2,
                "pe": -5.0,
                "pb": 1.0,
                "return_20d": 0.12,
                "return_60d": 0.25,
            },
        ]
    )

    assert [security["code"] for security in ranked] == ["600000"]
