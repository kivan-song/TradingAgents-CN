from datetime import datetime, timezone

from app.models.quant_research import (
    BacktestRunDetail,
    BacktestRunListResponse,
    BacktestRunResponse,
)


def _backtest_payload() -> dict:
    return {
        "backtest_id": "backtest-1",
        "research_run_id": "run-1",
        "status": "succeeded",
        "stage": "completed",
        "progress_percent": 100,
        "created_at": datetime(2024, 2, 1, tzinfo=timezone.utc),
        "started_at": datetime(2024, 2, 1, 0, 1, tzinfo=timezone.utc),
        "finished_at": datetime(2024, 2, 1, 0, 2, tzinfo=timezone.utc),
        "metrics": {"annualized_return": 0.12},
        "equity_curve": [{"trade_date": "2024-01-02", "equity": 100_000.0}],
        "fills": [{"code": "600000", "quantity": 100}],
        "rejections": [{"code": "000001", "reason": "insufficient_cash"}],
        "cash": 1_234.5,
        "positions": {"600000": 100},
        "definition": {
            "strategy_id": "a_share_quality_value_momentum_v1",
            "start_date": "2024-01-01",
            "end_date": "2024-01-31",
            "frequency": "weekly",
            "data_version": "data-v1",
            "top_n": 10,
            "initial_cash": 100_000,
            "universe_mode": "transitional",
            "execution_rules_version": "total_return_v2",
            "corporate_action_mode": "qfq_total_return_chain_v1",
        },
        "strategy_version": "a_share_quality_value_momentum_v1",
        "data_version": "data-v1",
        "research_source": "tushare",
        "start_date": "2024-01-01",
        "end_date": "2024-01-31",
        "frequency": "weekly",
        "universe_mode": "transitional",
        "experiment_id": "experiment-1",
        "definition_hash": "definition-hash",
        "market_data_version": {"status": "verified"},
        "warning": "公司行动按前复权总收益链计量，不提供逐笔分红流水。",
        "corporate_action_mode": "qfq_total_return_chain_v1",
        "execution_rules_version": "total_return_v2",
        "corporate_action_adjustments": [{"code": "600000", "adjustment": 12.34}],
    }


def test_backtest_detail_preserves_task_and_success_result_contract_fields():
    detail = BacktestRunDetail.model_validate(_backtest_payload())

    assert detail.rejections == [{"code": "000001", "reason": "insufficient_cash"}]
    assert detail.cash == 1_234.5
    assert detail.positions == {"600000": 100}
    assert detail.definition is not None
    assert detail.definition.strategy_id == "a_share_quality_value_momentum_v1"
    assert detail.definition.frequency == "weekly"
    assert detail.market_data_version == {"status": "verified"}
    assert detail.corporate_action_adjustments == [{"code": "600000", "adjustment": 12.34}]


def test_backtest_response_envelopes_validate_single_and_list_results():
    envelope = {
        "success": True,
        "data": _backtest_payload(),
        "message": "ok",
        "timestamp": datetime(2024, 2, 1, tzinfo=timezone.utc),
    }

    assert BacktestRunResponse.model_validate(envelope).data.backtest_id == "backtest-1"
    assert BacktestRunListResponse.model_validate({**envelope, "data": [envelope["data"]]}).data[0].warning
