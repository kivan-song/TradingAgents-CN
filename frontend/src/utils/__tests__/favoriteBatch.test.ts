import { describe, expect, it } from 'vitest'
import {
  buildFavoriteBatchTitle,
  getFavoriteBatchSelectionError,
  parseFavoriteBatchSelection,
  removeFavoriteBatchCode,
  serializeFavoriteBatchSelection,
} from '../favoriteBatch'

describe('favorite batch route helpers', () => {
  it('serializes valid selected stocks once and preserves order', () => {
    expect(serializeFavoriteBatchSelection([
      { stock_code: '600519' },
      { stock_code: 'AAPL' },
      { stock_code: '600519' },
    ])).toBe('600519,AAPL')
  })

  it('parses, trims, deduplicates and caps route codes at ten', () => {
    expect(parseFavoriteBatchSelection(
      '600519, AAPL,600519,,,,000001,000002,000003,000004,000005,000006,000007,000008,000009',
    )).toEqual(['600519', 'AAPL', '000001', '000002', '000003', '000004', '000005', '000006', '000007', '000008'])
  })

  it('builds the favorite batch title from a supplied date', () => {
    expect(buildFavoriteBatchTitle(new Date(2026, 7, 2))).toBe('自选股批量分析 - 2026-08-02')
  })

  it('rejects empty, oversized, and code-less selections before navigation', () => {
    expect(getFavoriteBatchSelectionError([])).toBe('请先选择要分析的股票')
    expect(getFavoriteBatchSelectionError(Array.from({ length: 11 }, (_, index) => ({ stock_code: `A${index}` })))).toBe('单次批量分析最多支持10只股票，请减少选择数量')
    expect(getFavoriteBatchSelectionError([{ stock_code: '' }, {}])).toBe('所选股票没有有效代码')
  })

  it('removes the selected code from the submitted batch list', () => {
    expect(removeFavoriteBatchCode(['600519', 'AAPL', '000001'], 1)).toEqual(['600519', '000001'])
  })
})
