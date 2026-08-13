import {
  formatBacktestCurrency,
  formatBacktestNumber,
  formatBacktestPercent
} from './backtestMetrics'

export interface BacktestComparisonMetricRow {
  annualized_return?: number | null
  max_drawdown?: number | null
  sharpe_ratio?: number | null
  calmar_ratio?: number | null
  turnover?: number | null
  transaction_cost?: number | null
  average_exposure?: number | null
  meets_both_targets?: boolean
}

export const BACKTEST_EXPERIMENT_GROUPS = [
  { key: 'baseline', label: '基准组' },
  { key: 'market_regime', label: '市场状态' },
  { key: 'drawdown_guard', label: '回撤保护' },
  { key: 'target_volatility', label: '目标波动率' },
  { key: 'combined_risk', label: '综合风控' },
  { key: 'stability_matrix', label: '稳定性矩阵' }
] as const

type BacktestExperimentGroupKey = (typeof BACKTEST_EXPERIMENT_GROUPS)[number]['key']

export interface BacktestComparisonDisplaySourceRow extends BacktestComparisonMetricRow {
  experiment_group: string | null
}

const experimentGroupLabels: Record<BacktestExperimentGroupKey, string> = Object.fromEntries(
  BACKTEST_EXPERIMENT_GROUPS.map(({ key, label }) => [key, label])
) as Record<BacktestExperimentGroupKey, string>

const isKnownExperimentGroup = (group: string | null): group is BacktestExperimentGroupKey =>
  group !== null && Object.prototype.hasOwnProperty.call(experimentGroupLabels, group)

export const formatExperimentGroup = (group: string | null): string => {
  if (isKnownExperimentGroup(group)) return experimentGroupLabels[group]
  return `未知实验组（${group ?? '未分组'}）`
}

export const formatComparisonRow = (row: BacktestComparisonMetricRow | null | undefined) => {
  const data = row ?? {}
  const meetsBothTargets = data.meets_both_targets === true

  return {
    annualizedReturn: formatBacktestPercent(data.annualized_return),
    maxDrawdown: formatBacktestPercent(data.max_drawdown),
    sharpeRatio: formatBacktestNumber(data.sharpe_ratio),
    calmarRatio: formatBacktestNumber(data.calmar_ratio),
    turnover: formatBacktestPercent(data.turnover),
    transactionCost: formatBacktestCurrency(data.transaction_cost),
    averageExposure: formatBacktestPercent(data.average_exposure),
    meetsBothTargets,
    targetStatus: row == null ? '未提供' : meetsBothTargets ? '同时达标' : '未同时达标'
  }
}

export const buildComparisonDisplayRows = (rows: BacktestComparisonDisplaySourceRow[]) => [
  ...BACKTEST_EXPERIMENT_GROUPS.map(({ key, label }) => ({
    experimentGroup: label,
    ...formatComparisonRow(rows.find(row => row.experiment_group === key))
  })),
  ...rows
    .filter(row => !isKnownExperimentGroup(row.experiment_group))
    .map(row => ({
      experimentGroup: formatExperimentGroup(row.experiment_group),
      ...formatComparisonRow(row)
    }))
]

const incomparableReasonLabels: Record<string, string> = {
  'experiments_not_comparable:strategy_id': '策略标识不一致',
  'experiments_not_comparable:start_date': '回测开始日期不一致',
  'experiments_not_comparable:end_date': '回测结束日期不一致',
  'experiments_not_comparable:frequency': '调仓频率不一致',
  'experiments_not_comparable:top_n': '持仓数量不一致',
  'experiments_not_comparable:initial_cash': '初始资金不一致',
  'experiments_not_comparable:universe_mode': '股票池范围不一致',
  'experiments_not_comparable:execution_rules_version': '执行规则版本不一致',
  'experiments_not_comparable:corporate_action_mode': '公司行动处理方式不一致',
  'experiments_not_comparable:data_version': '数据版本不一致',
  'experiments_not_comparable:cost_rules': '成本规则不一致',
  'experiments_not_comparable:market_data_version': '市场数据版本不一致',
  'experiments_not_comparable:benchmark_index': '基准指数不一致',
  'experiments_not_comparable:benchmark_version': '基准版本不一致',
  'experiments_not_comparable:risk_free_rate': '无风险利率不一致'
}

export const formatIncomparableReason = (reason: string): string =>
  incomparableReasonLabels[reason] || `比较口径不一致：${reason}`

export const formatMainTargetVolatility = (targetVolatility: number | null): string =>
  typeof targetVolatility === 'number' && Number.isFinite(targetVolatility)
    ? formatBacktestPercent(targetVolatility)
    : '未提供'

const riskLevels = [
  { key: '0.0', label: '空仓（0%）' },
  { key: '0.3', label: '低仓位（30%）' },
  { key: '0.6', label: '中仓位（60%）' },
  { key: '1.0', label: '满仓（100%）' }
] as const

export const formatRiskLevelDurations = (exposureDays: Record<string, number> | null | undefined) =>
  riskLevels.map(({ key, label }) => {
    const days = exposureDays?.[key]
    return {
      label,
      value:
        typeof days === 'number' && Number.isFinite(days) && days >= 0
          ? `${Math.round(days)} 个交易日`
          : '-'
    }
  })
