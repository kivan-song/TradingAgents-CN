import { describe, expect, it } from 'vitest'
import { formatBacktestTime } from '../quantResearchBacktest'

describe('formatBacktestTime', () => {
  it('将 UTC 时间显示为上海时间', () => {
    expect(formatBacktestTime('2026-08-11T00:58:11Z')).toBe('2026/08/11 08:58:11')
  })

  it('不会重复转换已经带上海时区的时间', () => {
    expect(formatBacktestTime('2026-08-11T08:58:11+08:00')).toBe('2026/08/11 08:58:11')
  })
})
