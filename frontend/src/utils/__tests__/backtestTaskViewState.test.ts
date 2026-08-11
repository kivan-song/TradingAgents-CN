import { describe, expect, it } from 'vitest'
import type { BacktestRunDetail } from '@/api/quantResearch'
import { getBacktestTaskViewState } from '../backtestTaskViewState'

const createTask = (status: BacktestRunDetail['status']): BacktestRunDetail => ({
  backtest_id: `task-${status}`,
  research_run_id: 'research-1',
  status,
  stage: 'computing_backtest',
  progress_percent: 50,
  created_at: '2026-08-11T10:00:00Z',
  started_at: null,
  finished_at: null,
  error_summary: null
})

describe('getBacktestTaskViewState', () => {
  it.each(['queued', 'running'] as const)('%s 任务禁用创建并展示安全离开提示', (status) => {
    expect(getBacktestTaskViewState(createTask(status))).toMatchObject({
      disableCreate: true,
      showSafeLeaveHint: true,
      showResultAction: false,
      statusLabel: status === 'queued' ? '排队中' : '运行中'
    })
  })

  it('成功任务可创建新回测并展示查看结果操作', () => {
    expect(getBacktestTaskViewState(createTask('succeeded'))).toMatchObject({
      disableCreate: false,
      showSafeLeaveHint: false,
      showResultAction: true,
      statusLabel: '已完成'
    })
  })

  it.each(['failed', 'cancelled'] as const)('%s 任务不禁用创建且不展示结果操作', (status) => {
    expect(getBacktestTaskViewState(createTask(status))).toMatchObject({
      disableCreate: false,
      showSafeLeaveHint: false,
      showResultAction: false,
      statusLabel: status === 'failed' ? '失败' : '已取消'
    })
  })
})
