import { describe, expect, it } from 'vitest'
import {
  buildComparisonDisplayRows,
  formatComparisonRow,
  formatExperimentGroup,
  formatIncomparableReason,
  formatMainTargetVolatility,
  formatRiskLevelDurations
} from '@/utils/backtestComparison'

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

  it('在固定六组后保留未知和未分组实验', () => {
    const rows = buildComparisonDisplayRows([
      { experiment_group: 'baseline', annualized_return: 0.1 },
      { experiment_group: 'custom_risk', annualized_return: 0.2 },
      { experiment_group: null, annualized_return: 0.3 }
    ])

    expect(rows.map(row => row.experimentGroup)).toEqual([
      '基准组',
      '市场状态',
      '回撤保护',
      '目标波动率',
      '综合风控',
      '稳定性矩阵',
      '未知实验组（custom_risk）',
      '未知实验组（未分组）'
    ])
    expect(rows.slice(-2).map(row => row.annualizedReturn)).toEqual(['20.00%', '30.00%'])
  })

  it('将与对象原型同名的实验组视为未知实验组', () => {
    expect(formatExperimentGroup('toString')).toBe('未知实验组（toString）')
  })

  it('将后端所有已有不可比原因格式化为中文', () => {
    expect(
      [
        'strategy_id',
        'start_date',
        'end_date',
        'frequency',
        'top_n',
        'initial_cash',
        'universe_mode',
        'execution_rules_version',
        'corporate_action_mode',
        'data_version',
        'cost_rules',
        'market_data_version',
        'benchmark_index',
        'benchmark_version',
        'risk_free_rate'
      ].map(field => formatIncomparableReason(`experiments_not_comparable:${field}`))
    ).toEqual([
      '策略标识不一致',
      '回测开始日期不一致',
      '回测结束日期不一致',
      '调仓频率不一致',
      '持仓数量不一致',
      '初始资金不一致',
      '股票池范围不一致',
      '执行规则版本不一致',
      '公司行动处理方式不一致',
      '数据版本不一致',
      '成本规则不一致',
      '市场数据版本不一致',
      '基准指数不一致',
      '基准版本不一致',
      '无风险利率不一致'
    ])
  })

  it('主参数目标波动率缺失时使用中文占位文本', () => {
    expect(formatMainTargetVolatility(null)).toBe('未提供')
    expect(formatMainTargetVolatility(0.08)).toBe('8.00%')
  })
})
