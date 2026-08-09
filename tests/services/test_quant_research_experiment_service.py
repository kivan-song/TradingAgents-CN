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
    right = service.create({"strategy_id": "b", "data_version": "v2", "execution_rules_version": "raw_open_close_v1"})

    with pytest.raises(ValueError, match="experiments_not_comparable:data_version"):
        service.assert_comparable(left, right)
