import { describe, expect, it } from 'vitest'
import { formatComparisonRow, formatRiskLevelDurations } from '@/utils/backtestComparison'

describe('回测实验对比格式化', () => {
  it('同时展示目标未达成和实际指标', () => {
    const row = formatComparisonRow({
      annualized_return: 0.08,
      max_drawdown: -0.04,
      sharpe_ratio: 1.2,
      calmar_ratio: 2,
      turnover: 1.1,
      transaction_cost: 123.45,
      average_exposure: 0.8,
      meets_both_targets: false
    })

    expect(row.meetsBothTargets).toBe(false)
    expect(row.targetStatus).toBe('未同时达标')
    expect(row.annualizedReturn).toBe('8.00%')
    expect(row.maxDrawdown).toBe('-4.00%')
    expect(row.transactionCost).toBe('¥123.45')
  })

  it('仅在收益和回撤均达标时标记为同时达标', () => {
    const row = formatComparisonRow({
      annualized_return: 0.12,
      max_drawdown: -0.04,
      meets_both_targets: true
    })

    expect(row.meetsBothTargets).toBe(true)
    expect(row.targetStatus).toBe('同时达标')
  })

  it('缺失实验组时显示未提供而非未达标', () => {
    const row = formatComparisonRow(undefined)

    expect(row.meetsBothTargets).toBe(false)
    expect(row.targetStatus).toBe('未提供')
    expect(row.annualizedReturn).toBe('-')
  })

  it('按固定风险档位格式化持续交易日', () => {
    expect(formatRiskLevelDurations({ '0.0': 2, '0.3': 4, '0.6': 0, '1.0': 8 })).toEqual([
      { label: '空仓（0%）', value: '2 个交易日' },
      { label: '低仓位（30%）', value: '4 个交易日' },
      { label: '中仓位（60%）', value: '0 个交易日' },
      { label: '满仓（100%）', value: '8 个交易日' }
    ])
  })

  it('缺少风险档位数据时显示占位符', () => {
    expect(formatRiskLevelDurations(undefined)).toEqual([
      { label: '空仓（0%）', value: '-' },
      { label: '低仓位（30%）', value: '-' },
      { label: '中仓位（60%）', value: '-' },
      { label: '满仓（100%）', value: '-' }
    ])
  })
})
