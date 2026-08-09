import { describe, expect, it } from 'vitest'
import { getResearchRunCounters } from '../quantResearchProgress'

describe('研究运行进度计数', () => {
  it('不会把未处理日期伪装成跳过', () => {
    expect(getResearchRunCounters({ total_signal_dates: 6, completed_signal_dates: 2, failed_signal_dates: [{ signal_date: '2024-01-31' }] })).toEqual({ completed: 2, failed: 1, skipped: 0, pending: 3 })
  })

  it('仅在后端明确返回跳过明细时统计跳过', () => {
    expect(getResearchRunCounters({ total_signal_dates: 6, completed_signal_dates: 2, failed_signal_dates: [{ signal_date: '2024-01-31' }], skipped_signal_dates: [{ signal_date: '2024-02-29' }] })).toEqual({ completed: 2, failed: 1, skipped: 1, pending: 2 })
  })
})
