from datetime import date

import pytest
from pydantic import ValidationError

from app.models.quant_research import (
    BacktestRunDetail,
    FactorSnapshotResponse,
    RebalanceFrequency,
    ResearchRunDetail,
    ResearchRunRequest,
    ResearchRunStage,
    ResearchRunStatus,
)


def test_回测详情序列化保留缺数诊断字段():
    """响应模型不得在 FastAPI 序列化时丢弃后端已生成的缺数诊断。"""
    detail = BacktestRunDetail(
        backtest_id="backtest-001",
        research_run_id="run-001",
        data_gaps=[{"signal_date": "2024-01-05", "reason": "snapshot_missing"}],
        effective_signal_dates=["2024-01-12"],
        signal_date_count=2,
        effective_signal_count=1,
        data_coverage=0.5,
        warmup_days=7,
    )

    assert detail.model_dump() == {
        "backtest_id": "backtest-001",
        "research_run_id": "run-001",
        "status": "queued",
        "stage": "queued",
        "progress_percent": 0,
        "created_at": None,
        "started_at": None,
        "finished_at": None,
        "error_summary": None,
        "metrics": None,
        "equity_curve": None,
        "fills": None,
        "rejections": None,
        "cash": None,
        "positions": None,
        "corporate_action_adjustments": None,
        "definition": None,
        "strategy_version": None,
        "data_version": None,
        "research_source": None,
        "start_date": None,
        "end_date": None,
        "frequency": None,
        "universe_mode": None,
        "experiment_id": None,
        "definition_hash": None,
        "market_data_version": None,
        "warning": None,
        "corporate_action_mode": None,
        "execution_rules_version": None,
        "data_gaps": [{"signal_date": "2024-01-05", "reason": "snapshot_missing"}],
        "effective_signal_dates": ["2024-01-12"],
        "signal_date_count": 2,
        "effective_signal_count": 1,
        "data_coverage": 0.5,
        "warmup_days": 7,
    }


def test_研究运行请求使用预期默认值():
    """策略版本、研究源和强制重建的默认值发生变化时，此测试应失败。"""
    request = ResearchRunRequest(
        start_date=date(2021, 1, 1),
        end_date=date(2021, 12, 31),
    )

    assert request.frequency.value == "weekly"
    assert request.strategy_version == "a_share_defensive_multifactor_v3"
    assert request.top_n == 10
    assert request.research_source == "tushare"
    assert request.force_rebuild is False


def test_研究运行请求接受组合参数():
    """移除组合参数或改变其值时，此测试应失败。"""
    request = ResearchRunRequest(
        start_date=date(2024, 1, 1),
        end_date=date(2024, 12, 31),
        frequency="weekly",
        top_n=10,
        initial_cash=100_000,
    )

    assert request.top_n == 10
    assert request.initial_cash == 100_000


def test_研究运行请求拒绝非_tushare_研究源():
    """移除研究源约束时，此测试应失败。"""
    with pytest.raises(ValidationError):
        ResearchRunRequest(
            start_date=date(2021, 1, 1),
            end_date=date(2021, 12, 31),
            research_source="akshare",
        )


def test_研究运行请求拒绝倒置日期范围():
    """移除开始日期不晚于结束日期的校验时，此测试应失败。"""
    with pytest.raises(ValidationError):
        ResearchRunRequest(
            start_date=date(2021, 12, 31),
            end_date=date(2021, 1, 1),
        )


def test_研究运行状态枚举包含约定值():
    """删除或改变研究运行状态值时，此测试应失败。"""
    assert {status.value for status in ResearchRunStatus} == {
        "queued",
        "running",
        "partial_success",
        "succeeded",
        "failed",
        "cancelled",
        "data_unavailable",
    }


def test_研究运行阶段枚举包含约定值():
    """删除或改变研究运行阶段值时，此测试应失败。"""
    assert {stage.value for stage in ResearchRunStage} == {
        "planning",
        "loading_data",
        "calculating_factors",
        "writing_snapshots",
        "summarizing",
    }


def test_运行详情和因子快照保留复现与进度字段():
    """删除运行追踪或快照复现字段时，此测试应失败。"""
    detail = ResearchRunDetail(
        run_id="run-001",
        strategy_version="a_share_quality_value_momentum_v1",
        data_version="2021-12-31",
        start_date=date(2021, 1, 1),
        end_date=date(2021, 12, 31),
    )
    snapshot = FactorSnapshotResponse(
        run_id="run-001",
        strategy_version="a_share_quality_value_momentum_v1",
        data_version="2021-12-31",
        signal_date=date(2021, 12, 31),
        symbol="000001.SZ",
        rank=1,
        factor_scores={"质量": 0.8},
    )

    assert detail.status is ResearchRunStatus.QUEUED
    assert detail.stage is ResearchRunStage.PLANNING
    assert detail.current_signal_date is None
    assert detail.frequency is RebalanceFrequency.WEEKLY
    assert detail.universe_mode == "transitional"
    assert detail.data_unavailable_signal_dates == []
    assert snapshot.research_source == "tushare"
    assert snapshot.frequency is RebalanceFrequency.WEEKLY
    assert snapshot.universe_mode == "transitional"


@pytest.mark.parametrize(
    "model_factory",
    [
        lambda: ResearchRunDetail(
            run_id="run-001",
            strategy_version="a_share_quality_value_momentum_v1",
            data_version="2021-12-31",
            frequency="monthly",
            start_date=date(2021, 1, 1),
            end_date=date(2021, 12, 31),
        ),
        lambda: FactorSnapshotResponse(
            run_id="run-001",
            strategy_version="a_share_quality_value_momentum_v1",
            data_version="2021-12-31",
            frequency="monthly",
            signal_date=date(2021, 12, 31),
            symbol="000001.SZ",
            rank=1,
            factor_scores={"质量": 0.8},
        ),
    ],
    ids=["运行详情", "因子快照"],
)
def test_研究运行详情与因子快照兼容显式月频(model_factory):
    assert model_factory().frequency is RebalanceFrequency.MONTHLY


@pytest.mark.parametrize(
    "model_factory",
    [
        lambda: ResearchRunRequest(
            start_date=date(2021, 1, 1), end_date=date(2021, 12, 31)
        ),
        lambda: ResearchRunDetail(
            run_id="run-001",
            strategy_version="a_share_quality_value_momentum_v1",
            data_version="2021-12-31",
            start_date=date(2021, 1, 1),
            end_date=date(2021, 12, 31),
        ),
        lambda: FactorSnapshotResponse(
            run_id="run-001",
            strategy_version="a_share_quality_value_momentum_v1",
            data_version="2021-12-31",
            signal_date=date(2021, 12, 31),
            symbol="000001.SZ",
            rank=1,
            factor_scores={"质量": 0.8},
        ),
    ],
    ids=["运行请求", "运行详情", "因子快照"],
)
def test_研究源不能在构造后改为非_tushare_来源(model_factory):
    """移除赋值校验时，此测试应失败。"""
    model = model_factory()

    with pytest.raises(ValidationError):
        model.research_source = "akshare"
