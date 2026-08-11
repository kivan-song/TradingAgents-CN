import { describe, expect, it } from 'vitest'
import { formatBacktestElapsed, formatBacktestTime, parseBacktestTime } from '../quantResearchBacktest'

describe('formatBacktestTime', () => {
  it('将 UTC 时间显示为上海时间', () => {
    expect(formatBacktestTime('2026-08-11T00:58:11Z')).toBe('2026/08/11 08:58:11')
  })

  it('不会重复转换已经带上海时区的时间', () => {
    expect(formatBacktestTime('2026-08-11T08:58:11+08:00')).toBe('2026/08/11 08:58:11')
  })

  it('灏嗘棤鏃跺尯鐨勫悗绔椂闂存寜 UTC 瑙ｆ瀽', () => {
    expect(parseBacktestTime('2026-08-11T10:37:07').toISOString()).toBe('2026-08-11T10:37:07.000Z')
    expect(formatBacktestTime('2026-08-11T10:37:07')).toBe('2026/08/11 18:37:07')
  })

  it('璁＄畻鏃犳椂鍖烘椂闂寸殑瀹炴椂鑰楁椂', () => {
    expect(formatBacktestElapsed('2026-08-11T10:37:07', Date.parse('2026-08-11T10:38:37Z'))).toBe('1 分钟')
  })
})
