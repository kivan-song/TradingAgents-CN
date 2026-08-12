import pytest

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


def test_defensive_v3_excludes_short_term_heat_and_uses_exact_weights_with_ranks():
    securities = [
        {
            "code": f"{index:06d}",
            "roe": float(index),
            "operating_cashflow_to_net_income": float(index) / 10,
            "pe": float(100 - index),
            "pb": float(100 - index) / 10,
            "robust_trend_return": float(index) / 100,
            "volatility_60d": float(100 - index) / 1000,
            "return_10d": 100.0 if index == 20 else 0.0,
            "ma20_deviation": 100.0 if index == 20 else 0.0,
        }
        for index in range(1, 21)
    ]

    ranked = FactorService().score(
        securities, strategy_id="a_share_defensive_multifactor_v3"
    )

    assert len(ranked) == 19
    assert "000020" not in {security["code"] for security in ranked}
    item = next(security for security in ranked if security["code"] == "000019")
    expected = (
        item["quality_score"] * 0.30
        + item["robust_trend_score"] * 0.30
        + item["low_volatility_score"] * 0.25
        + item["value_score"] * 0.15
    )
    assert item["composite_score"] == pytest.approx(expected)
    assert [security["rank"] for security in ranked] == list(range(1, 20))


def test_defensive_v3_excludes_incomplete_inputs_like_v2():
    ranked = FactorService().score(
        [
            {
                "code": "600000",
                "roe": 20.0,
                "operating_cashflow_to_net_income": 1.2,
                "pe": 10.0,
                "pb": 1.0,
                "robust_trend_return": 0.15,
                "volatility_60d": 0.10,
                "return_10d": 0.01,
                "ma20_deviation": 0.01,
            },
            {
                "code": "600001",
                "roe": 18.0,
                "operating_cashflow_to_net_income": 1.1,
                "pe": 12.0,
                "pb": 1.2,
                "robust_trend_return": 0.12,
                "volatility_60d": 0.11,
                "return_10d": 10.0,
                "ma20_deviation": 10.0,
            },
            {
                "code": "600002",
                "roe": 18.0,
                "operating_cashflow_to_net_income": 1.1,
                "pe": 12.0,
                "pb": 1.2,
                "robust_trend_return": 0.12,
                "return_10d": 0.01,
                "ma20_deviation": 0.01,
            },
        ],
        strategy_id="a_share_defensive_multifactor_v3",
    )

    assert [security["code"] for security in ranked] == ["600000"]


def test_defensive_v3_excludes_exactly_five_percent_by_combined_heat_score():
    securities = [
        {
            "code": f"{index:06d}",
            "roe": float(index),
            "operating_cashflow_to_net_income": float(index) / 10,
            "pe": float(100 - index),
            "pb": float(100 - index) / 10,
            "robust_trend_return": float(index) / 100,
            "volatility_60d": float(100 - index) / 1000,
            "return_10d": -float(index),
            "ma20_deviation": -float(index),
        }
        for index in range(1, 21)
    ]
    securities[18]["return_10d"] = 0.0
    securities[18]["ma20_deviation"] = 100.0
    securities[19]["return_10d"] = 100.0
    securities[19]["ma20_deviation"] = -100.0

    ranked = FactorService().score(
        securities, strategy_id="a_share_defensive_multifactor_v3"
    )

    assert len(ranked) == 19
    assert "000019" not in {security["code"] for security in ranked}
    assert "000020" in {security["code"] for security in ranked}


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("roe", float("nan")),
        ("operating_cashflow_to_net_income", float("inf")),
        ("pe", float("inf")),
        ("pb", float("inf")),
        ("robust_trend_return", float("-inf")),
        ("volatility_60d", float("nan")),
        ("volatility_60d", 0.0),
        ("volatility_60d", -0.1),
        ("return_10d", float("inf")),
        ("ma20_deviation", float("-inf")),
    ],
)
def test_defensive_v3_rejects_non_finite_or_non_positive_factor_inputs(
    field, invalid_value
):
    valid = {
        "roe": 20.0,
        "operating_cashflow_to_net_income": 1.2,
        "pe": 10.0,
        "pb": 1.0,
        "robust_trend_return": 0.15,
        "volatility_60d": 0.10,
        "return_10d": 0.01,
        "ma20_deviation": 0.01,
    }
    securities = [
        {**valid, "code": f"valid-{index:02d}", "return_10d": float(index)}
        for index in range(20)
    ]
    securities.extend(
        {**valid, "code": f"invalid-{index:02d}", field: invalid_value}
        for index in range(20)
    )

    ranked = FactorService().score(
        securities, strategy_id="a_share_defensive_multifactor_v3"
    )

    assert len(ranked) == 19
    assert all(security["code"].startswith("valid-") for security in ranked)
