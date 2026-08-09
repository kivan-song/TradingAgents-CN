export interface ResearchRunProgress {
  total_signal_dates: number
  completed_signal_dates: number
  failed_signal_dates?: unknown[]
  skipped_signal_dates?: unknown[]
}

export const getResearchRunCounters = (run: ResearchRunProgress | null) => {
  const completed = run?.completed_signal_dates || 0
  const failed = run?.failed_signal_dates?.length || 0
  const skipped = run?.skipped_signal_dates?.length || 0
  const total = run?.total_signal_dates || 0

  return { completed, failed, skipped, pending: Math.max(0, total - completed - failed - skipped) }
}
