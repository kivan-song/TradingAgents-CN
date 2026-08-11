import type { BacktestRunStatus } from '@/api/quantResearch'

export interface BacktestRecoveryTask {
  backtest_id: string
  status: BacktestRunStatus
  created_at: string
}

export interface BacktestRecoveryState {
  activeBacktestId?: string
  resultBacktestId?: string
  shouldPoll: boolean
}

const newestFirst = (left: BacktestRecoveryTask, right: BacktestRecoveryTask) =>
  new Date(right.created_at).getTime() - new Date(left.created_at).getTime()

export const getBacktestRecoveryState = (
  tasks: BacktestRecoveryTask[]
): BacktestRecoveryState => {
  const activeTask = tasks
    .filter(({ status }) => status === 'queued' || status === 'running')
    .sort(newestFirst)[0]

  if (activeTask) {
    return { activeBacktestId: activeTask.backtest_id, shouldPoll: true }
  }

  const resultTask = tasks
    .filter(({ status }) => status === 'succeeded')
    .sort(newestFirst)[0]

  return resultTask
    ? { resultBacktestId: resultTask.backtest_id, shouldPoll: false }
    : { shouldPoll: false }
}
