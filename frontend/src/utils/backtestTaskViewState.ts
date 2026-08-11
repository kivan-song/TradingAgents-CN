import type { BacktestRunDetail } from '@/api/quantResearch'

export interface BacktestTaskViewState {
  disableCreate: boolean
  showSafeLeaveHint: boolean
  showResultAction: boolean
  statusLabel: string
}

const statusLabels: Record<BacktestRunDetail['status'], string> = {
  queued: '排队中',
  running: '运行中',
  succeeded: '已完成',
  failed: '失败',
  cancelled: '已取消'
}

export const getBacktestTaskViewState = (
  task: Pick<BacktestRunDetail, 'status'>
): BacktestTaskViewState => {
  const isActive = task.status === 'queued' || task.status === 'running'

  return {
    disableCreate: isActive,
    showSafeLeaveHint: isActive,
    showResultAction: task.status === 'succeeded',
    statusLabel: statusLabels[task.status]
  }
}
