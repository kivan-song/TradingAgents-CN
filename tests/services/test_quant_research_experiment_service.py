import pytest

from app.services.quant_research.experiment_service import ExperimentService


def test_experiment_definition_is_canonical_and_immutable():
    service = ExperimentService()
    definition = {
        "strategy_id": "a_share_quality_value_robust_trend_v2",
        "start_date": "2021-01-01",
        "end_date": "2024-12-31",
        "frequency": "monthly",
        "top_n": 30,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "data_version": "tushare:2024-12-31:abc",
    }

    experiment = service.create(definition)

    assert experiment["experiment_id"]
    assert len(experiment["definition_hash"]) == 64
    assert experiment["definition"] == definition
    assert service.definition_hash(dict(reversed(list(definition.items())))) == experiment["definition_hash"]


def test_experiment_comparison_rejects_different_execution_or_data_versions():
    service = ExperimentService()
    left = service.create({"strategy_id": "a", "data_version": "v1", "execution_rules_version": "raw_open_close_v1"})
    right = service.create({"strategy_id": "a", "data_version": "v2", "execution_rules_version": "raw_open_close_v1"})

    with pytest.raises(ValueError, match="experiments_not_comparable:data_version"):
        service.assert_comparable(left, right)


@pytest.mark.parametrize(
    "field, left_value, right_value",
    [
        ("strategy_id", "a", "b"),
        ("initial_cash", 100_000, 200_000),
        ("corporate_action_mode", "qfq_total_return_chain_v1", "unadjusted_raw_price"),
    ],
)
def test_experiment_comparison_rejects_different_portfolio_or_corporate_action_fields(
    field, left_value, right_value
):
    """遗漏可比字段时，此测试应失败。"""
    service = ExperimentService()
    shared = {
        "strategy_id": "a",
        "initial_cash": 100_000,
        "corporate_action_mode": "qfq_total_return_chain_v1",
    }
    left = service.create({**shared, field: left_value})
    right = service.create({**shared, field: right_value})

    with pytest.raises(ValueError, match=f"experiments_not_comparable:{field}"):
        service.assert_comparable(left, right)
