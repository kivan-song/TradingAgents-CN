const STANDARD_TRADE_COLUMNS = [
  ['trade_date', 'date', 'execution_date'],
  ['symbol', 'code'],
  ['side', 'action', 'direction'],
  ['quantity', 'qty'],
  ['price'],
  ['amount', 'value'],
  ['fee', 'cost']
]

const findExistingKey = (keys: string[], candidates: string[]) =>
  candidates.find((candidate) => keys.includes(candidate))

export const getBacktestTradeColumns = (fills: Array<Record<string, unknown>>): string[] => {
  const keys = Array.from(new Set(fills.flatMap((fill) => Object.keys(fill))))
  const columns = STANDARD_TRADE_COLUMNS.map((candidates) => findExistingKey(keys, candidates) || candidates[0])
  return [...columns, ...keys.filter((key) => !columns.includes(key))]
}

const isDateKey = (key: string) =>
  /(^|_)(date|time|at)$|(^|_)(trade|execution|signal)_date$/.test(key.toLowerCase())

const isCurrencyKey = (key: string) =>
  /(^|_)(amount|value|fee|cost|cash|equity|turnover)$/.test(key.toLowerCase())

const formatDate = (value: string) => {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString('zh-CN', { hour12: false })
}

export const formatBacktestTradeValue = (value: unknown, key: string): string => {
  if (value == null || value === '') return '-'
  if (typeof value === 'number') {
    return Number.isFinite(value)
      ? value.toLocaleString('zh-CN', { maximumFractionDigits: isCurrencyKey(key) ? 2 : 4 })
      : '-'
  }
  if (typeof value === 'string') return isDateKey(key) ? formatDate(value) : value
  if (typeof value === 'boolean') return value ? '是' : '否'
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}
