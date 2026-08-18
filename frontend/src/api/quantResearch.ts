import { ApiClient, type ApiResponse } from './request'

export type RebalanceFrequency = 'weekly' | 'monthly'
export type ResearchRunStatus =
  | 'queued'
  | 'running'
  | 'partial_success'
  | 'data_unavailable'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
export type ResearchRunStage =
  | 'planning'
  | 'loading_data'
  | 'calculating_factors'
  | 'writing_snapshots'
  | 'summarizing'

export interface QuantResearchDataStatus {
  stock_basic_count: number
  daily_quotes_count: number
  financial_records_count: number
  latest_daily_quote_date: string | null
  latest_financial_announcement_date: string | null
  last_successful_trade_date: string | null
  last_validation_at: string | null
  validation_status: 'pending' | 'passed' | 'failed'
  scheduler_job_id: string
  ready: boolean
  blocking_reasons: string[]
  requirements: Array<{
    id: 'stock_basics' | 'daily_quotes' | 'financial_records'
    ready: boolean
    count: number
  }>
}

export interface ResearchRunRequest {
  start_date: string
  end_date: string
  frequency: RebalanceFrequency
  strategy_version: string
  top_n: number
  initial_cash: number
  force_rebuild: boolean
}

export interface DataGapDiagnostic {
  signal_date: string
  reason?: string
  snapshot_exclusions?: Record<string, number>
  universe_exclusions?: Record<string, number>
}

export interface StrategyDefinition {
  id: string
  name: string
  top_n: number
  initial_cash: number
  frequencies: RebalanceFrequency[]
  factors: Record<string, number | string>
  portfolio_constraints?: Record<string, number | string>
}

export interface ResearchRunDetail {
  run_id: string
  strategy_version: string
  data_version: string
  research_source: 'tushare'
  frequency: RebalanceFrequency
  status: ResearchRunStatus
  stage: ResearchRunStage
  start_date: string
  end_date: string
  total_signal_dates: number
  completed_signal_dates: number
  failed_signal_dates?: Array<{ signal_date: string; error: string }>
  skipped_signal_dates?: Array<{ signal_date: string; reason?: string }>
  data_unavailable_signal_dates?: DataGapDiagnostic[]
  current_signal_date: string | null
  heartbeat_at: string | null
  error_summary: string | null
  universe_mode: string
  created_at?: string | null
  updated_at?: string | null
  finished_at?: string | null
}

export interface FactorSnapshot {
  run_id: string
  strategy_version: string
  data_version: string
  research_source: 'tushare'
  frequency: RebalanceFrequency
  signal_trade_date: string
  planned_execution_date?: string
  symbol: string
  rank: number
  factor_scores: Record<string, number>
  universe_mode: string
}

export interface FactorSnapshotResult {
  strategy_version: string
  data_version: string
  signal_date: string
  candidates: FactorSnapshot[]
}

export interface BacktestResult {
  backtest_id: string
  strategy_version: string
  warning?: string | null
  corporate_action_mode?: string | null
  metrics: BacktestMetrics
}

export interface BacktestMetrics {
  cumulative_return?: number | null
  net_return?: number | null
  gross_return?: number | null
  annualized_return?: number | null
  max_drawdown?: number | null
  max_drawdown_duration?: number | null
  annualized_volatility?: number | null
  sharpe_ratio?: number | null
  sortino_ratio?: number | null
  calmar_ratio?: number | null
  turnover?: number | null
  two_sided_turnover?: number | null
  annualized_turnover?: number | null
  transaction_cost?: number | null
  cost_to_gross_profit?: number | null
  fill_count?: number | null
  average_stock_exposure?: number | null
  average_cash_ratio?: number | null
  exposure_days?: Record<'0.0' | '0.3' | '0.6' | '1.0', number> | null
  blocked_risk_exit_count?: number | null
  blocked_risk_exit_reasons?: Record<string, number> | null
  rejection_reasons?: Record<string, number> | null
}

export interface BacktestDefinition {
  top_n?: number | null
  initial_cash?: number | null
}

export type BacktestRunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface BacktestRunDetail {
  backtest_id: string
  research_run_id: string
  status: BacktestRunStatus
  stage: string
  progress_percent: number
  progress_current_date?: string | null
  progress_completed?: number | null
  progress_total?: number | null
  progress_message?: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  error_summary: string | null
  metrics?: BacktestResult['metrics'] | null
  equity_curve?: Array<{ trade_date: string; equity: number }> | null
  fills?: Array<Record<string, unknown>> | null
  rejections?: Array<Record<string, unknown>> | null
  cash?: number
  positions?: Record<string, number>
  strategy_version?: string
  data_version?: string
  start_date?: string
  end_date?: string
  frequency?: string
  market_data_version?: Record<string, unknown>
  warning?: string
  corporate_action_mode?: string
  execution_rules_version?: string
  corporate_action_adjustments?: Array<Record<string, unknown>> | null
  definition?: BacktestDefinition | null
  data_gaps?: DataGapDiagnostic[] | null
  effective_signal_dates?: string[] | null
  signal_date_count?: number | null
  effective_signal_count?: number | null
  data_coverage?: number | null
  warmup_days?: number | null
}

export type BacktestExperimentGroup =
  | 'baseline'
  | 'market_regime'
  | 'drawdown_guard'
  | 'target_volatility'
  | 'combined_risk'
  | 'stability_matrix'

export interface BacktestComparisonRow {
  backtest_id: string
  experiment_group: string | null
  annualized_return: number | null
  max_drawdown: number | null
  sharpe_ratio: number | null
  calmar_ratio: number | null
  turnover: number | null
  transaction_cost: number | null
  average_exposure: number | null
  meets_both_targets: boolean
}

export interface BacktestComparisonDetail {
  comparable: boolean
  common_definition: Record<string, unknown>
  incomparable_reasons: string[]
  target: {
    annualized_return: number
    max_drawdown: number
  }
  rows: BacktestComparisonRow[]
  stability_matrix: {
    position_counts: number[]
    drawdown_threshold_offsets: number[]
    target_volatilities: number[]
    main_parameters: {
      top_n: number | null
      target_volatility: number | null
    }
  }
}

export const quantResearchApi = {
  getStrategy: () => ApiClient.get<StrategyDefinition>('/api/quant-research/strategy'),
  getStrategies: () => ApiClient.get<StrategyDefinition[]>('/api/quant-research/strategies'),
  getDataStatus: () => ApiClient.get<QuantResearchDataStatus>('/api/quant-research/data-status'),
  createResearchRun: (request: ResearchRunRequest) =>
    ApiClient.post<ResearchRunDetail>('/api/quant-research/research-runs', request, {
      showLoading: true
    }),
  listResearchRuns: () => ApiClient.get<ResearchRunDetail[]>('/api/quant-research/research-runs'),
  getResearchRun: (runId: string) =>
    ApiClient.get<ResearchRunDetail>(`/api/quant-research/research-runs/${runId}`),
  resumeResearchRun: (runId: string) =>
    ApiClient.post<ResearchRunDetail>(`/api/quant-research/research-runs/${runId}/resume`),
  cancelResearchRun: (runId: string) =>
    ApiClient.post<ResearchRunDetail>(`/api/quant-research/research-runs/${runId}/cancel`),
  listBacktests: (researchRunId: string): Promise<ApiResponse<BacktestRunDetail[]>> =>
    ApiClient.get<BacktestRunDetail[]>(
      `/api/quant-research/research-runs/${researchRunId}/backtests`
    ),
  createBacktest: (researchRunId: string): Promise<ApiResponse<BacktestRunDetail>> =>
    ApiClient.post<BacktestRunDetail>(
      '/api/quant-research/backtests',
      {
        research_run_id: researchRunId
      },
      {
        retryCount: 0,
        showLoading: false
      }
    ),
  getBacktest: (backtestId: string): Promise<ApiResponse<BacktestRunDetail>> =>
    ApiClient.get<BacktestRunDetail>(`/api/quant-research/backtests/${backtestId}`),
  compareBacktests: (backtestIds: string[]): Promise<ApiResponse<BacktestComparisonDetail>> =>
    ApiClient.post<BacktestComparisonDetail>('/api/quant-research/backtests/compare', {
      backtest_ids: backtestIds
    }),
  getSnapshotDates: (strategyVersion: string, dataVersion: string) =>
    ApiClient.get<{ signal_dates: string[] }>('/api/quant-research/snapshot-dates', {
      strategy_version: strategyVersion,
      data_version: dataVersion
    }),
  getSnapshots: (strategyVersion: string, dataVersion: string, signalDate: string) =>
    ApiClient.get<FactorSnapshotResult>(
      '/api/quant-research/snapshots',
      {
        strategy_version: strategyVersion,
        data_version: dataVersion,
        signal_date: signalDate
      },
      { showLoading: true }
    )
}
