export interface BacktestMetricValues {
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
  two_sided_turnover?: number | null
  annualized_turnover?: number | null
  transaction_cost?: number | null
  cost_to_gross_profit?: number | null
  fill_count?: number | null
}

export interface BacktestMetricItem {
  label: string
  value: string
}

export interface BacktestMetricGroup {
  title: '收益' | '风险' | '交易'
  items: BacktestMetricItem[]
}

const isFiniteNumber = (value: unknown): value is number =>
  typeof value === 'number' && Number.isFinite(value)

export const formatBacktestPercent = (value: unknown): string =>
  isFiniteNumber(value) ? `${(value * 100).toFixed(2)}%` : '-'

export const formatBacktestNumber = (value: unknown, maximumFractionDigits = 4): string =>
  isFiniteNumber(value)
    ? value.toLocaleString('zh-CN', { maximumFractionDigits })
    : '-'

export const formatBacktestCurrency = (value: unknown): string =>
  isFiniteNumber(value)
    ? `¥${value.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
    : '-'

export const buildBacktestMetricGroups = (
  metrics: BacktestMetricValues | null | undefined
): BacktestMetricGroup[] => {
  const data = metrics ?? {}
  return [
    {
      title: '收益',
      items: [
        { label: '累计收益', value: formatBacktestPercent(data.cumulative_return) },
        { label: '年化收益', value: formatBacktestPercent(data.annualized_return) },
        { label: '毛收益率', value: formatBacktestPercent(data.gross_return) },
        { label: '净收益率', value: formatBacktestPercent(data.net_return) }
      ]
    },
    {
      title: '风险',
      items: [
        { label: '最大回撤', value: formatBacktestPercent(data.max_drawdown) },
        { label: '最大回撤持续天数', value: formatBacktestNumber(data.max_drawdown_duration, 0) },
        { label: '年化波动率', value: formatBacktestPercent(data.annualized_volatility) },
        { label: '夏普比率', value: formatBacktestNumber(data.sharpe_ratio) },
        { label: '索提诺比率', value: formatBacktestNumber(data.sortino_ratio) },
        { label: '卡玛比率', value: formatBacktestNumber(data.calmar_ratio) }
      ]
    },
    {
      title: '交易',
      items: [
        { label: '双边换手率', value: formatBacktestPercent(data.two_sided_turnover) },
        { label: '年化换手率', value: formatBacktestPercent(data.annualized_turnover) },
        { label: '交易成本', value: formatBacktestCurrency(data.transaction_cost) },
        { label: '成本占毛收益', value: formatBacktestPercent(data.cost_to_gross_profit) },
        { label: '成交笔数', value: formatBacktestNumber(data.fill_count, 0) }
      ]
    }
  ]
}
