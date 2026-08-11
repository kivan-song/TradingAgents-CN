import { describe, expect, it } from 'vitest'
import { buildResearchRunDetailRoute } from '../quantResearchRoutes'

describe('buildResearchRunDetailRoute', () => {
  it('为研究运行构造详情页路由', () => {
    expect(buildResearchRunDetailRoute('research-run-001')).toEqual({
      name: 'QuantResearchRunDetail',
      params: { runId: 'research-run-001' }
    })
  })

  it('拒绝空的研究运行 ID，避免跳转到无效详情页', () => {
    expect(() => buildResearchRunDetailRoute('')).toThrow('研究运行 ID 不能为空')
  })
})
