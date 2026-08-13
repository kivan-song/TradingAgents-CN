import asyncio
import json
import math

from app.services.quant_research.experiment_comparison_service import (
    ExperimentComparisonService,
)


def test_compare_rejects_duplicate_backtest_ids_as_one_backtest():
    service = ExperimentComparisonService(
        {"quant_research_backtests": _Backtests([_backtest("baseline", "baseline")])}
    )

    try:
        asyncio.run(service.compare(["baseline", "baseline"]))
    except ValueError as error:
        assert str(error) == "at_least_two_backtests_required"
    else:
        raise AssertionError("duplicate IDs must not satisfy the two-backtest requirement")


def test_compare_rejects_duplicate_backtest_ids_among_distinct_ids():
    service = ExperimentComparisonService(
        {
            "quant_research_backtests": _Backtests(
                [_backtest("baseline", "baseline"), _backtest("combined", "combined_risk")]
            )
        }
    )

    try:
        asyncio.run(service.compare(["baseline", "combined", "baseline"]))
    except ValueError as error:
        assert str(error) == "at_least_two_backtests_required"
    else:
        raise AssertionError("duplicate IDs must be rejected even with distinct IDs")


def test_compare_reports_every_definition_difference_and_masks_non_common_values():
    baseline = _backtest("baseline", "baseline")
    changed = _backtest(
        "changed",
        "combined_risk",
        definition={
            **baseline["definition"],
            "strategy_id": "different_strategy",
            "start_date": "2024-02-01",
            "end_date": "2025-01-31",
            "frequency": "monthly",
            "top_n": 8,
            "initial_cash": 200_000,
            "universe_mode": "different_universe",
            "execution_rules_version": "execution-v2",
            "corporate_action_mode": "corporate-action-v2",
            "data_version": "snapshot-v2",
            "risk_free_rate": 0.03,
            "experiment_group": "combined_risk",
        },
        cost_rules={"rate": 0.001, "min": 10.0, "stamp_duty_rate": 0.001},
        market_data_version={"status": "verified", "content_hash": "market-v2"},
        benchmark_version={"index_code": "000905.SH", "content_hash": "benchmark-v2"},
    )
    service = ExperimentComparisonService(
        {"quant_research_backtests": _Backtests([baseline, changed])}
    )

    result = asyncio.run(service.compare(["baseline", "changed"]))

    assert result["incomparable_reasons"] == [
        "experiments_not_comparable:strategy_id",
        "experiments_not_comparable:start_date",
        "experiments_not_comparable:end_date",
        "experiments_not_comparable:frequency",
        "experiments_not_comparable:top_n",
        "experiments_not_comparable:initial_cash",
        "experiments_not_comparable:universe_mode",
        "experiments_not_comparable:execution_rules_version",
        "experiments_not_comparable:corporate_action_mode",
        "experiments_not_comparable:data_version",
        "experiments_not_comparable:cost_rules",
        "experiments_not_comparable:market_data_version",
        "experiments_not_comparable:benchmark_index",
        "experiments_not_comparable:benchmark_version",
        "experiments_not_comparable:risk_free_rate",
    ]
    assert result["common_definition"] == {
        "history_range": {"start_date": None, "end_date": None},
        "data_version": None,
        "market_data_version": None,
        "cost_rules": None,
        "corporate_action_mode": None,
        "execution_rules_version": None,
        "benchmark_index": None,
        "benchmark_version": None,
        "risk_free_rate": None,
    }


def test_compare_masks_non_finite_and_boolean_metrics_from_response_and_target_check():
    invalid = _backtest(
        "baseline",
        "baseline",
        metrics={
            "annualized_return": math.nan,
            "max_drawdown": math.inf,
            "sharpe_ratio": True,
            "calmar_ratio": -math.inf,
            "turnover": True,
            "transaction_cost": math.nan,
        },
        exposure_curve=[
            {"exposure": math.nan},
            {"exposure": math.inf},
            {"exposure": True},
        ],
    )
    companion = _backtest("combined", "combined_risk")
    service = ExperimentComparisonService(
        {"quant_research_backtests": _Backtests([invalid, companion])}
    )

    result = asyncio.run(service.compare(["baseline", "combined"]))
    row = result["rows"][0]

    assert row == {
        "backtest_id": "baseline",
        "experiment_group": "baseline",
        "annualized_return": None,
        "max_drawdown": None,
        "sharpe_ratio": None,
        "calmar_ratio": None,
        "turnover": None,
        "transaction_cost": None,
        "average_exposure": None,
        "meets_both_targets": False,
    }


def test_compare_does_not_leak_non_standard_numbers_from_main_parameters():
    baseline = _backtest(
        "baseline",
        "baseline",
        definition={
            **_backtest("ignored", "baseline")["definition"],
            "top_n": math.inf,
            "risk_config": {"enabled": True, "target_volatility": math.nan},
        },
    )
    companion = _backtest("combined", "combined_risk")
    service = ExperimentComparisonService(
        {"quant_research_backtests": _Backtests([baseline, companion])}
    )

    result = asyncio.run(service.compare(["baseline", "combined"]))

    assert result["stability_matrix"]["main_parameters"] == {
        "top_n": None,
        "target_volatility": None,
    }
    json.dumps(result, allow_nan=False)


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, _length):
        return list(self.rows)


class _Backtests:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, _projection):
        identifiers = set(query["backtest_id"]["$in"])
        return _Cursor(
            [row for row in self.rows if row["backtest_id"] in identifiers]
        )


def _backtest(backtest_id, experiment_group, **overrides):
    definition = {
        "strategy_id": "a_share_defensive_multifactor_v3",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "qfq_total_return_chain_v1",
        "data_version": "snapshot-v1",
        "experiment_group": experiment_group,
        "risk_config": {"enabled": experiment_group != "baseline", "target_volatility": 0.08},
    }
    return {
        "backtest_id": backtest_id,
        "definition": definition,
        "cost_rules": {"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005},
        "market_data_version": {"status": "verified", "content_hash": "market-v1"},
        "benchmark_version": {"index_code": "000300.SH", "content_hash": "benchmark-v1"},
        "metrics": {
            "annualized_return": 0.08,
            "max_drawdown": -0.04,
            "sharpe_ratio": 1.2,
            "calmar_ratio": 2.0,
            "turnover": 1.1,
            "transaction_cost": 123.45,
        },
        "exposure_curve": [{"exposure": 0.7}, {"exposure": 0.9}],
        **overrides,
    }


def test_compare_preserves_six_experiment_order_and_reports_unmet_targets():
    rows = [
        _backtest("combined", "combined_risk"),
        _backtest("volatility", "target_volatility"),
        _backtest("baseline", "baseline"),
        _backtest("market", "market_regime"),
        _backtest("drawdown", "drawdown_guard"),
        _backtest("stability", "stability_matrix"),
    ]
    service = ExperimentComparisonService({"quant_research_backtests": _Backtests(rows)})

    result = asyncio.run(
        service.compare(["combined", "volatility", "baseline", "market", "drawdown", "stability"])
    )

    assert [row["backtest_id"] for row in result["rows"]] == [
        "baseline",
        "market",
        "drawdown",
        "volatility",
        "combined",
        "stability",
    ]
    assert result["target"] == {"annualized_return": 0.10, "max_drawdown": -0.05}
    assert result["rows"][0]["annualized_return"] == 0.08
    assert result["rows"][0]["meets_both_targets"] is False
    assert result["rows"][0]["average_exposure"] == 0.8


def test_compare_reports_all_required_common_definition_fields_and_version_mismatch():
    baseline = _backtest("baseline", "baseline")
    changed = _backtest(
        "combined",
        "combined_risk",
        market_data_version={"status": "verified", "content_hash": "market-v2"},
        benchmark_version={"index_code": "000300.SH", "content_hash": "benchmark-v2"},
    )
    service = ExperimentComparisonService(
        {"quant_research_backtests": _Backtests([baseline, changed])}
    )

    result = asyncio.run(service.compare(["combined", "baseline"]))

    assert result["common_definition"] == {
        "history_range": {"start_date": "2024-01-01", "end_date": "2024-12-31"},
        "data_version": "snapshot-v1",
        "market_data_version": None,
        "cost_rules": {"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005},
        "corporate_action_mode": "qfq_total_return_chain_v1",
        "execution_rules_version": "raw_open_close_v1",
        "benchmark_index": "000300.SH",
        "benchmark_version": None,
        "risk_free_rate": 0.0,
    }
    assert result["comparable"] is False
    assert result["incomparable_reasons"] == [
        "experiments_not_comparable:market_data_version",
        "experiments_not_comparable:benchmark_version",
    ]


def test_compare_exposes_fixed_stability_matrix_without_replacing_main_parameters():
    main = _backtest(
        "baseline",
        "baseline",
        definition={
            **_backtest("ignored", "baseline")["definition"],
            "top_n": 10,
            "risk_config": {"enabled": True, "target_volatility": 0.08},
        },
    )
    companion = _backtest("combined", "combined_risk")
    service = ExperimentComparisonService(
        {"quant_research_backtests": _Backtests([main, companion])}
    )

    result = asyncio.run(service.compare(["baseline", "combined"]))

    assert result["stability_matrix"] == {
        "position_counts": [8, 10],
        "drawdown_threshold_offsets": [-0.005, 0.005],
        "target_volatilities": [0.07, 0.08, 0.09],
        "main_parameters": {"top_n": 10, "target_volatility": 0.08},
    }


def test_compare_rejects_unknown_backtest_id():
    service = ExperimentComparisonService(
        {"quant_research_backtests": _Backtests([_backtest("baseline", "baseline")])}
    )

    try:
        asyncio.run(service.compare(["baseline", "missing"]))
    except KeyError as error:
        assert str(error) == "'backtest_not_found'"
    else:
        raise AssertionError("缺失回测必须返回明确错误")
