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
