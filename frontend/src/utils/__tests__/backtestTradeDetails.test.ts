import { describe, expect, it } from 'vitest'
import { formatBacktestTradeValue, getBacktestTradeColumns } from '../backtestTradeDetails'

describe('回测交易明细工具', () => {
  it('按交易语义优先排列字段并保留动态字段', () => {
    expect(getBacktestTradeColumns([
      { fee: 1, symbol: '000001.SZ', trade_date: '2024-01-02', side: 'buy', quantity: 100 }
    ])).toEqual(['trade_date', 'symbol', 'side', 'quantity', 'price', 'amount', 'fee'])
  })

  it('格式化交易明细中的空值、日期和数字', () => {
    expect(formatBacktestTradeValue(null, 'price')).toBe('-')
    expect(formatBacktestTradeValue('2024-01-02', 'trade_date')).toContain('2024')
    expect(formatBacktestTradeValue(1234.5678, 'price')).toBe('1,234.5678')
  })

  it('不修改未知文本和对象值的业务含义', () => {
    expect(formatBacktestTradeValue('buy', 'side')).toBe('buy')
    expect(formatBacktestTradeValue({ source: 'raw' }, 'metadata')).toBe('{"source":"raw"}')
  })
})
