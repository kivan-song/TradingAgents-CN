import { describe, expect, it, vi } from 'vitest'
import { loadQuantResearchInitialData } from '../quantResearchInitialLoad'

const deferred = <T>() => {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(result => {
    resolve = result
  })
  return { promise, resolve }
}

describe('策略研究初始加载', () => {
  it('运行列表未返回时立即交付已返回的固定策略', async () => {
    const strategy = deferred<{ name: string }>()
    const status = deferred<{ latest_daily_quote_date: string }>()
    const runs = deferred<string[]>()
    const onStrategy = vi.fn()
    const onStatus = vi.fn()
    const onRuns = vi.fn()

    void loadQuantResearchInitialData({
      getStrategy: () => strategy.promise,
      getDataStatus: () => status.promise,
      listRuns: () => runs.promise,
      onStrategy,
      onDataStatus: onStatus,
      onRuns
    })

    strategy.resolve({ name: '质量价值动量' })
    await Promise.resolve()

    expect(onStrategy).toHaveBeenCalledWith({ name: '质量价值动量' })
    expect(onRuns).not.toHaveBeenCalled()

    status.resolve({ latest_daily_quote_date: '2024-06-28' })
    runs.resolve([])
    await Promise.resolve()
  })
})
