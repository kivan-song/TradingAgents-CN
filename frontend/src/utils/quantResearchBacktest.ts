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

export interface BacktestAutoOpenState {
  backtestId?: string
  shouldNotifyCompletion: boolean
}

export const getCurrentBacktestTask = <T extends BacktestRecoveryTask>(
  tasks: T[]
): T | undefined => {
  const activeTask = [...tasks]
    .filter(({ status }) => status === 'queued' || status === 'running')
    .sort(newestFirst)[0]

  return activeTask || [...tasks].sort(newestFirst)[0]
}

export const parseBacktestTime = (value: string | null | undefined): Date | null => {
  if (!value) return null
  const normalized = value.trim()
  const hasTimezone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized)
  const date = new Date(hasTimezone ? normalized : `${normalized}Z`)
  return Number.isNaN(date.getTime()) ? null : date
}

export const formatBacktestTime = (value: string | null | undefined): string => {
  if (!value) return '-'
  const date = parseBacktestTime(value)
  if (!date) return value
  return date.toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false
  }).replace(/\./g, '/')
}

export const formatBacktestElapsed = (startedAt: string, now = Date.now()): string => {
  const started = parseBacktestTime(startedAt)
  if (!started) return '-'
  const elapsedSeconds = Math.max(0, Math.floor((now - started.getTime()) / 1000))
  const minutes = Math.floor(elapsedSeconds / 60)
  return minutes ? `${minutes} 分钟` : `${elapsedSeconds} 秒`
}

const newestFirst = (left: BacktestRecoveryTask, right: BacktestRecoveryTask) =>
  (parseBacktestTime(right.created_at)?.getTime() || 0) - (parseBacktestTime(left.created_at)?.getTime() || 0)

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

export const getBacktestAutoOpenState = (
  tasks: BacktestRecoveryTask[],
  previousActiveBacktestId: string | undefined,
  automaticallyOpenedBacktestIds: ReadonlySet<string>
): BacktestAutoOpenState => {
  const { resultBacktestId } = getBacktestRecoveryState(tasks)

  if (!resultBacktestId || automaticallyOpenedBacktestIds.has(resultBacktestId)) {
    return { shouldNotifyCompletion: false }
  }

  return {
    backtestId: resultBacktestId,
    shouldNotifyCompletion: previousActiveBacktestId === resultBacktestId
  }
}
