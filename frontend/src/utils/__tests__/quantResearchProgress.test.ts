import { describe, expect, it } from 'vitest'
import { getResearchRunCounters, getResearchRunProgressPercent } from '../quantResearchProgress'

describe('研究运行进度计数', () => {
  it('不会把未处理日期伪装成跳过', () => {
    expect(getResearchRunCounters({ total_signal_dates: 6, completed_signal_dates: 2, failed_signal_dates: [{ signal_date: '2024-01-31' }] })).toEqual({ completed: 2, failed: 1, skipped: 0, unavailable: 0, pending: 3 })
  })

  it('仅在后端明确返回跳过明细时统计跳过', () => {
    expect(getResearchRunCounters({ total_signal_dates: 6, completed_signal_dates: 2, failed_signal_dates: [{ signal_date: '2024-01-31' }], skipped_signal_dates: [{ signal_date: '2024-02-29' }] })).toEqual({ completed: 2, failed: 1, skipped: 1, unavailable: 0, pending: 2 })
  })

  it('将部分成功中的数据不可用日期计为已处理', () => {
    expect(getResearchRunCounters({
      total_signal_dates: 6,
      completed_signal_dates: 2,
      failed_signal_dates: [{ signal_date: '2024-01-31' }],
      skipped_signal_dates: [{ signal_date: '2024-02-29' }],
      data_unavailable_signal_dates: [
        { signal_date: '2024-03-31' },
        { signal_date: '2024-04-30' }
      ]
    })).toEqual({ completed: 2, failed: 1, skipped: 1, unavailable: 2, pending: 0 })
  })

  it('全部缺数时不保留待处理日期', () => {
    expect(getResearchRunCounters({
      total_signal_dates: 3,
      completed_signal_dates: 0,
      data_unavailable_signal_dates: [
        { signal_date: '2024-01-31' },
        { signal_date: '2024-02-29' },
        { signal_date: '2024-03-31' }
      ]
    })).toEqual({ completed: 0, failed: 0, skipped: 0, unavailable: 3, pending: 0 })
  })

  it('部分成功与全缺数都显示为已完成处理进度', () => {
    expect(getResearchRunProgressPercent({
      total_signal_dates: 2,
      completed_signal_dates: 1,
      data_unavailable_signal_dates: [{ signal_date: '2024-01-31' }]
    })).toBe(100)
    expect(getResearchRunProgressPercent({
      total_signal_dates: 3,
      completed_signal_dates: 0,
      data_unavailable_signal_dates: [
        { signal_date: '2024-01-31' },
        { signal_date: '2024-02-29' },
        { signal_date: '2024-03-31' }
      ]
    })).toBe(100)
  })
})
