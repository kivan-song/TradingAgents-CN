import { describe, expect, it } from 'vitest'
import {
  getBacktestAutoOpenState,
  getBacktestRecoveryState,
  getCurrentBacktestTask
} from '../quantResearchBacktest'

describe('getBacktestRecoveryState', () => {
  it('优先恢复执行中的任务，而不是最近完成的结果', () => {
    const state = getBacktestRecoveryState([
      { backtest_id: 'done', status: 'succeeded', created_at: '2026-08-11T09:00:00Z' },
      { backtest_id: 'running', status: 'running', created_at: '2026-08-11T10:00:00Z' }
    ])

    expect(state).toMatchObject({ activeBacktestId: 'running', shouldPoll: true })
    expect(state.resultBacktestId).toBeUndefined()
  })

  it('没有活动任务时恢复最新的成功结果', () => {
    const state = getBacktestRecoveryState([
      { backtest_id: 'old', status: 'succeeded', created_at: '2026-08-10T09:00:00Z' },
      { backtest_id: 'new', status: 'succeeded', created_at: '2026-08-11T09:00:00Z' }
    ])

    expect(state).toMatchObject({ resultBacktestId: 'new', shouldPoll: false })
  })

  it('忽略失败和取消任务，并为列表为空返回不轮询', () => {
    expect(
      getBacktestRecoveryState([
        { backtest_id: 'failed', status: 'failed', created_at: '2026-08-11T10:00:00Z' },
        { backtest_id: 'cancelled', status: 'cancelled', created_at: '2026-08-11T11:00:00Z' }
      ])
    ).toEqual({ shouldPoll: false })
    expect(getBacktestRecoveryState([])).toEqual({ shouldPoll: false })
  })
  it('刷新详情页时为最近成功任务安排一次自动展示', () => {
    const tasks = [{ backtest_id: 'done', status: 'succeeded' as const, created_at: '2026-08-11T10:00:00Z' }]

    expect(getBacktestAutoOpenState(tasks, undefined, new Set())).toEqual({
      backtestId: 'done',
      shouldNotifyCompletion: false
    })
    expect(getBacktestAutoOpenState(tasks, undefined, new Set(['done']))).toEqual({
      shouldNotifyCompletion: false
    })
  })

  it('活动任务转成成功时自动展示并提示完成', () => {
    expect(
      getBacktestAutoOpenState(
        [{ backtest_id: 'running', status: 'succeeded', created_at: '2026-08-11T10:00:00Z' }],
        'running',
        new Set()
      )
    ).toEqual({ backtestId: 'running', shouldNotifyCompletion: true })
  })
})

describe('getCurrentBacktestTask', () => {
  it('有活动任务时只选择活动任务作为当前回测', () => {
    const tasks = [
      { backtest_id: 'latest', status: 'succeeded' as const, created_at: '2026-08-11T11:00:00Z' },
      { backtest_id: 'running', status: 'running' as const, created_at: '2026-08-11T10:00:00Z' }
    ]

    expect(getCurrentBacktestTask(tasks)?.backtest_id).toBe('running')
  })

  it('没有活动任务时选择最新的一次回测', () => {
    const tasks = [
      { backtest_id: 'old', status: 'succeeded' as const, created_at: '2026-08-10T09:00:00Z' },
      { backtest_id: 'latest', status: 'failed' as const, created_at: '2026-08-11T09:00:00Z' }
    ]

    expect(getCurrentBacktestTask(tasks)?.backtest_id).toBe('latest')
  })
})
