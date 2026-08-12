import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const listSource = readFileSync(
  new URL('../../views/QuantResearch/ResearchRunList.vue', import.meta.url),
  'utf8'
)
const apiSource = readFileSync(
  new URL('../../api/quantResearch.ts', import.meta.url),
  'utf8'
)

describe('策略研究创建页的策略选择', () => {
  it('从策略列表接口读取全部策略，并允许提交历史版本', () => {
    expect(listSource).toContain('quantResearchApi.getStrategies()')
    expect(listSource).toContain('v-model="runForm.strategy_version"')
    expect(listSource).toContain('strategyOptions')
    expect(apiSource).toContain('strategy_version: string')
    expect(apiSource).not.toContain("strategy_version: 'a_share_defensive_multifactor_v3'")
  })
})
