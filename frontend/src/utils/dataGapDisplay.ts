export interface DataGapSummaryInput {
  data_gaps?: unknown
  effective_signal_dates?: unknown
  signal_date_count?: unknown
}

const getEffectiveSignalDates = (value: unknown): string[] =>
  Array.isArray(value)
    ? value
        .filter((date): date is string => typeof date === 'string')
        .map(date => date.trim())
        .filter(Boolean)
    : []

export const formatDataGapSummary = (input: DataGapSummaryInput = {}) => {
  const effectiveSignalDates = getEffectiveSignalDates(input.effective_signal_dates)
  const signalDateCount = input.signal_date_count
  const coverage =
    typeof signalDateCount === 'number' && Number.isFinite(signalDateCount) && signalDateCount > 0
      ? `${((effectiveSignalDates.length / signalDateCount) * 100).toFixed(2)}%`
      : '-'

  return {
    gapCount: Array.isArray(input.data_gaps) ? input.data_gaps.length : 0,
    coverage,
    firstEffectiveDate: effectiveSignalDates.length ? [...effectiveSignalDates].sort()[0] : '-'
  }
}

export const formatBlockedRiskExitReason = (reason: string) =>
  (
    {
      missing_or_invalid_raw_open: '缺失或无效的原始开盘价'
    } as Record<string, string>
  )[reason] || '风险退出原因未知'
