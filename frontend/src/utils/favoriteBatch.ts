export interface FavoriteBatchStock {
  stock_code?: string | null
}

const MAX_BATCH_SIZE = 10

const normalizeCodes = (codes: unknown[]): string[] => Array.from(new Set(
  codes
    .map((code) => String(code ?? '').trim().toUpperCase())
    .filter(Boolean),
)).slice(0, MAX_BATCH_SIZE)

export const serializeFavoriteBatchSelection = (stocks: FavoriteBatchStock[]): string =>
  normalizeCodes(stocks.map((stock) => stock.stock_code)).join(',')

export const getFavoriteBatchSelectionError = (stocks: FavoriteBatchStock[]): string | undefined => {
  if (stocks.length === 0) return '请先选择要分析的股票'
  if (stocks.length > MAX_BATCH_SIZE) return '单次批量分析最多支持10只股票，请减少选择数量'
  if (!serializeFavoriteBatchSelection(stocks)) return '所选股票没有有效代码'
  return undefined
}

export const parseFavoriteBatchSelection = (value: unknown): string[] =>
  normalizeCodes(String(value ?? '').split(','))

export const removeFavoriteBatchCode = (codes: string[], index: number): string[] =>
  codes.filter((_, currentIndex) => currentIndex !== index)

export const buildFavoriteBatchTitle = (now = new Date()): string => {
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `自选股批量分析 - ${year}-${month}-${day}`
}
