import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const detailSource = readFileSync(
  new URL('../../views/QuantResearch/ResearchRunDetail.vue', import.meta.url),
  'utf8'
)
const listSource = readFileSync(
  new URL('../../views/QuantResearch/ResearchRunList.vue', import.meta.url),
  'utf8'
)

describe('策略研究回测口径文案', () => {
  it('详情页准确说明前复权总收益链且不对历史任务作统一断言', () => {
    expect(detailSource).toContain('成交使用下一交易日原始开盘价')
    expect(detailSource).toContain('持仓期净值按前复权总收益链计量')
    expect(detailSource).toContain('不提供逐笔分红流水')
    expect(detailSource).toContain('历史任务以结果中的口径提示和公司行为处理字段为准')
    expect(detailSource).not.toContain('净值使用原始收盘价')
    expect(detailSource).not.toContain('结果不含公司行为调整')
  })

  it('创建页不把固定策略持仓数写死为30只', () => {
    expect(listSource).toContain('持仓数以创建回测参数为准（默认 10 只）')
    expect(listSource).toContain('top_n: 10')
    expect(listSource).not.toContain('strategy.top_n')
    expect(listSource).not.toContain('30 只')
  })
})
