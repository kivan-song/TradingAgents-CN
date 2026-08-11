import { afterEach, describe, expect, it, vi } from 'vitest'
import { createBacktestPollingScheduler } from '../backtestPolling'

describe('回测轮询调度器', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('上一次请求未完成时不会并发触发下一次请求', async () => {
    vi.useFakeTimers()
    let resolveRequest!: () => void
    const request = vi.fn(() => new Promise<void>((resolve) => {
      resolveRequest = resolve
    }))
    const scheduler = createBacktestPollingScheduler({ request, intervalMs: 1000 })

    scheduler.start()
    expect(request).toHaveBeenCalledTimes(1)

    scheduler.trigger()
    await vi.advanceTimersByTimeAsync(1000)
    expect(request).toHaveBeenCalledTimes(1)

    resolveRequest()
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(1000)
    expect(request).toHaveBeenCalledTimes(2)
  })

  it('停止后不会继续安排轮询', async () => {
    vi.useFakeTimers()
    let resolveRequest!: () => void
    const request = vi.fn(() => new Promise<void>((resolve) => {
      resolveRequest = resolve
    }))
    const scheduler = createBacktestPollingScheduler({ request, intervalMs: 1000 })

    scheduler.start()
    scheduler.stop()
    resolveRequest()
    await vi.advanceTimersByTimeAsync(2000)

    expect(request).toHaveBeenCalledTimes(1)
    expect(scheduler.isRunning).toBe(false)
  })

  it('请求失败后仍会继续调度', async () => {
    vi.useFakeTimers()
    const request = vi.fn()
      .mockRejectedValueOnce(new Error('请求失败'))
      .mockResolvedValue(undefined)
    const scheduler = createBacktestPollingScheduler({ request, intervalMs: 1000 })

    scheduler.start()
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(1000)

    expect(request).toHaveBeenCalledTimes(2)
  })
})
