from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.quant_research.strategy_registry import StrategyRegistry


class RebalanceFrequency(str, Enum):
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class BacktestRequest(BaseModel):
    start_date: date
    end_date: date
    frequency: RebalanceFrequency = RebalanceFrequency.WEEKLY
    top_n: int = Field(default=10, ge=1, le=100)


class SnapshotPreviewRequest(BaseModel):
    signal_date: date


class ResearchRunStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PARTIAL_SUCCESS = "partial_success"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DATA_UNAVAILABLE = "data_unavailable"


class BacktestRunStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ResearchRunStage(str, Enum):
    PLANNING = "planning"
    LOADING_DATA = "loading_data"
    CALCULATING_FACTORS = "calculating_factors"
    WRITING_SNAPSHOTS = "writing_snapshots"
    SUMMARIZING = "summarizing"


class ResearchRunRequest(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    start_date: date
    end_date: date
    frequency: RebalanceFrequency = RebalanceFrequency.WEEKLY
    strategy_version: str = "a_share_defensive_multifactor_v3"
    top_n: int = Field(default=10, ge=1, le=100)
    initial_cash: float = Field(default=100_000, gt=0)
    research_source: Literal["tushare"] = "tushare"
    force_rebuild: bool = False

    @model_validator(mode="after")
    def 校验日期范围(self) -> "ResearchRunRequest":
        if self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        try:
            strategy = StrategyRegistry().get(self.strategy_version)
        except ValueError as exc:
            raise ValueError(f"不支持的策略版本: {self.strategy_version}") from exc
        if self.frequency.value not in strategy["frequencies"]:
            raise ValueError(
                f"策略 {self.strategy_version} 不支持 {self.frequency.value} 调仓频率"
            )
        if "top_n" not in self.model_fields_set:
            object.__setattr__(self, "top_n", strategy["top_n"])
        if self.top_n != strategy["top_n"]:
            raise ValueError(
                f"策略 {self.strategy_version} 的目标持仓数必须为 {strategy['top_n']}"
            )
        return self


class ResearchRunDetail(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    run_id: str
    strategy_version: str
    data_version: str
    research_source: Literal["tushare"] = "tushare"
    frequency: RebalanceFrequency = RebalanceFrequency.WEEKLY
    status: ResearchRunStatus = ResearchRunStatus.QUEUED
    stage: ResearchRunStage = ResearchRunStage.PLANNING
    start_date: date
    end_date: date
    total_signal_dates: int = Field(default=0, ge=0)
    completed_signal_dates: int = Field(default=0, ge=0)
    current_signal_date: date | None = None
    heartbeat_at: datetime | None = None
    error_summary: str | None = None
    universe_mode: str = "transitional"
    data_unavailable_signal_dates: list[dict[str, Any]] = Field(default_factory=list)


class BacktestMetrics(BaseModel):
    cumulative_return: float | None = None
    net_return: float | None = None
    gross_return: float | None = None
    annualized_return: float | None = None
    max_drawdown: float | None = None
    max_drawdown_duration: int | None = None
    annualized_volatility: float | None = None
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    calmar_ratio: float | None = None
    turnover: float | None = None
    two_sided_turnover: float | None = None
    annualized_turnover: float | None = None
    transaction_cost: float | None = None
    cost_to_gross_profit: float | None = None
    fill_count: int | None = None


class BacktestDefinition(BaseModel):
    strategy_id: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    frequency: RebalanceFrequency | None = None
    data_version: str | None = None
    top_n: int | None = None
    initial_cash: float | None = None
    universe_mode: str | None = None
    execution_rules_version: str | None = None
    corporate_action_mode: str | None = None


class BacktestRunDetail(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    backtest_id: str
    research_run_id: str
    status: BacktestRunStatus = BacktestRunStatus.QUEUED
    stage: str = "queued"
    progress_percent: int = Field(default=0, ge=0, le=100)
    progress_current_date: date | None = None
    progress_completed: int | None = Field(default=None, ge=0)
    progress_total: int | None = Field(default=None, ge=0)
    progress_message: str | None = None
    created_at: datetime | None = None
    started_at: datetime | None = None
    heartbeat_at: datetime | None = None
    finished_at: datetime | None = None
    error_summary: str | None = None
    metrics: BacktestMetrics | None = None
    equity_curve: list[dict] | None = None
    fills: list[dict] | None = None
    rejections: list[dict] | None = None
    cash: float | None = None
    positions: dict[str, int] | None = None
    corporate_action_adjustments: list[dict] | None = None
    definition: BacktestDefinition | None = None
    strategy_version: str | None = None
    data_version: str | None = None
    research_source: Literal["tushare"] | None = None
    start_date: date | None = None
    end_date: date | None = None
    frequency: RebalanceFrequency | None = None
    universe_mode: str | None = None
    experiment_id: str | None = None
    definition_hash: str | None = None
    market_data_version: dict[str, Any] | None = None
    warning: str | None = None
    corporate_action_mode: str | None = None
    execution_rules_version: str | None = None
    data_gaps: list[dict[str, Any]] | None = None
    effective_signal_dates: list[str] | None = None
    signal_date_count: int | None = None
    effective_signal_count: int | None = None
    data_coverage: float | None = None
    warmup_days: int | None = None


class BacktestRunResponse(BaseModel):
    success: bool
    data: BacktestRunDetail
    message: str
    timestamp: datetime


class BacktestRunListResponse(BaseModel):
    success: bool
    data: list[BacktestRunDetail]
    message: str
    timestamp: datetime


class BacktestCompareRequest(BaseModel):
    backtest_ids: list[str] = Field(min_length=2, max_length=10)


class BacktestComparisonRow(BaseModel):
    backtest_id: str
    experiment_group: str | None = None
    annualized_return: float | None = None
    max_drawdown: float | None = None
    sharpe_ratio: float | None = None
    calmar_ratio: float | None = None
    turnover: float | None = None
    transaction_cost: float | None = None
    average_exposure: float | None = None
    meets_both_targets: bool


class BacktestComparisonDetail(BaseModel):
    comparable: bool
    common_definition: dict[str, Any]
    incomparable_reasons: list[str]
    target: dict[str, float]
    rows: list[BacktestComparisonRow]
    stability_matrix: dict[str, Any]


class BacktestComparisonResponse(BaseModel):
    success: bool
    data: BacktestComparisonDetail
    message: str
    timestamp: datetime


class FactorSnapshotResponse(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    run_id: str
    strategy_version: str
    data_version: str
    research_source: Literal["tushare"] = "tushare"
    frequency: RebalanceFrequency = RebalanceFrequency.WEEKLY
    signal_date: date
    symbol: str
    rank: int = Field(ge=1)
    factor_scores: dict[str, float]
    universe_mode: str = "transitional"
