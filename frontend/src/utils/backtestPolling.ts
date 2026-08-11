export interface BacktestPollingSchedulerOptions {
  request: () => Promise<void>
  intervalMs: number
}

export interface BacktestPollingScheduler {
  start: () => void
  stop: () => void
  trigger: () => void
  readonly isRunning: boolean
}

export const createBacktestPollingScheduler = ({
  request,
  intervalMs,
}: BacktestPollingSchedulerOptions): BacktestPollingScheduler => {
  let running = false
  let pending = false
  let timer: ReturnType<typeof setTimeout> | undefined

  const scheduleNext = (): void => {
    if (!running || pending) return
    timer = setTimeout(() => {
      timer = undefined
      trigger()
    }, intervalMs)
  }

  const trigger = (): void => {
    if (!running || pending) return
    if (timer !== undefined) {
      clearTimeout(timer)
      timer = undefined
    }

    pending = true
    let requestResult: Promise<void>
    try {
      requestResult = request()
    } catch {
      requestResult = Promise.resolve()
    }

    Promise.resolve(requestResult).catch(() => undefined).finally(() => {
      pending = false
      scheduleNext()
    })
  }

  const start = (): void => {
    if (running) return
    running = true
    trigger()
  }

  const stop = (): void => {
    running = false
    if (timer !== undefined) {
      clearTimeout(timer)
      timer = undefined
    }
  }

  return {
    start,
    stop,
    trigger,
    get isRunning() {
      return running
    },
  }
}
