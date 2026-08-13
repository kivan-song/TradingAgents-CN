import { describe, expect, it } from 'vitest'
import { formatBlockedRiskExitReason, formatDataGapSummary } from '../dataGapDisplay'

describe('formatDataGapSummary', () => {
  it('根据有效信号日期和计划信号数计算缺口摘要', () => {
    expect(
      formatDataGapSummary({
        data_gaps: [{ signal_date: '2021-08-13', reason: 'no_eligible_candidates' }],
        effective_signal_dates: ['2021-11-12'],
        signal_date_count: 2
      })
    ).toEqual({
      gapCount: 1,
      coverage: '50.00%',
      firstEffectiveDate: '2021-11-12'
    })
  })

  it('按字典序返回最早有效信号日', () => {
    expect(
      formatDataGapSummary({
        effective_signal_dates: ['2021-11-12', '2021-08-13', '2021-10-15'],
        signal_date_count: 3
      })
    ).toEqual({
      gapCount: 0,
      coverage: '100.00%',
      firstEffectiveDate: '2021-08-13'
    })
  })

  it('在分母缺失、为零或非法时安全降级', () => {
    expect(formatDataGapSummary({ data_gaps: [], effective_signal_dates: [], signal_date_count: 0 }))
      .toEqual({ gapCount: 0, coverage: '-', firstEffectiveDate: '-' })
    expect(formatDataGapSummary({ effective_signal_dates: ['2021-11-12'] })).toEqual({
      gapCount: 0,
      coverage: '-',
      firstEffectiveDate: '2021-11-12'
    })
    expect(
      formatDataGapSummary({ effective_signal_dates: ['2021-11-12'], signal_date_count: Number.NaN })
    ).toEqual({ gapCount: 0, coverage: '-', firstEffectiveDate: '2021-11-12' })
    expect(
      formatDataGapSummary({ effective_signal_dates: ['2021-11-12'], signal_date_count: Infinity })
    ).toEqual({ gapCount: 0, coverage: '-', firstEffectiveDate: '2021-11-12' })
    expect(
      formatDataGapSummary({ effective_signal_dates: ['2021-11-12'], signal_date_count: -1 })
    ).toEqual({ gapCount: 0, coverage: '-', firstEffectiveDate: '2021-11-12' })
  })

  it('忽略空白或异常的有效信号日期', () => {
    expect(
      formatDataGapSummary({
        effective_signal_dates: ['', '  ', null, '2021-11-12'],
        signal_date_count: 2
      })
    ).toEqual({
      gapCount: 0,
      coverage: '50.00%',
      firstEffectiveDate: '2021-11-12'
    })
  })
})

describe('formatBlockedRiskExitReason', () => {
  it('将未知风险退出机器码安全降级为中文提示', () => {
    expect(formatBlockedRiskExitReason('unexpected_machine_code')).toBe('风险退出原因未知')
  })
})
