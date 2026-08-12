import { describe, expect, it } from 'vitest'
import { buildBacktestMetricGroups } from '@/utils/backtestMetrics'

describe('回测指标展示', () => {
  it('按收益、风险、交易分组生成指标', () => {
    const groups = buildBacktestMetricGroups({
      annualized_return: 0.1,
      max_drawdown: -0.05,
      transaction_cost: 88
    })

    expect(groups.map(group => group.title)).toEqual(['收益', '风险', '交易'])
    expect(groups[0].items.find(item => item.label === '年化收益')?.value).toBe('10.00%')
    expect(groups[1].items.find(item => item.label === '最大回撤')?.value).toBe('-5.00%')
    expect(groups[2].items.find(item => item.label === '交易成本')?.value).toBe('¥88.00')
  })

  it('对历史回测缺失、空值和非有限值安全显示占位符', () => {
    const groups = buildBacktestMetricGroups({
      annualized_return: Number.NaN,
      max_drawdown: Number.POSITIVE_INFINITY,
      transaction_cost: null
    })

    expect(groups.flatMap(group => group.items).every(item => typeof item.value === 'string')).toBe(true)
    expect(groups[0].items.find(item => item.label === '年化收益')?.value).toBe('-')
    expect(groups[1].items.find(item => item.label === '最大回撤')?.value).toBe('-')
    expect(groups[2].items.find(item => item.label === '交易成本')?.value).toBe('-')
  })
})
