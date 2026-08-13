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

type DataUnavailableSignalDate = {
  signal_date?: unknown
  reason?: unknown
  snapshot_exclusions?: unknown
  universe_exclusions?: unknown
}

const dataGapReasonLabels: Record<string, string> = {
  no_eligible_candidates: '无可用候选',
  snapshot_missing: '缺少因子快照'
}

const exclusionReasonLabels: Record<string, string> = {
  missing_required_data: '缺少必需数据',
  listing_age: '上市时长不足'
}

const formatExclusionStatistics = (value: unknown) => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return '无'

  const items = Object.entries(value)
    .filter(([, count]) => typeof count === 'number' && Number.isFinite(count) && count >= 0)
    .map(([reason, count]) => `${exclusionReasonLabels[reason] || '未知排除原因'} ${count}`)

  return items.length ? items.join('、') : '无'
}

export const formatDataUnavailableSignalDate = (item: DataUnavailableSignalDate) => {
  const signalDate = typeof item.signal_date === 'string' && item.signal_date.trim()
    ? item.signal_date.trim()
    : '未知日期'
  const reason = typeof item.reason === 'string' ? item.reason : ''

  return `${signalDate}：${dataGapReasonLabels[reason] || '数据不可用'}；快照排除：${formatExclusionStatistics(item.snapshot_exclusions)}；股票池排除：${formatExclusionStatistics(item.universe_exclusions)}`
}
