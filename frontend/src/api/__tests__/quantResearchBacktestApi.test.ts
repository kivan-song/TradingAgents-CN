import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../request', () => ({
  ApiClient: {
    get: vi.fn(),
    post: vi.fn()
  }
}))

import { quantResearchApi } from '../quantResearch'
import { ApiClient } from '../request'

describe('quantResearchApi.createBacktest', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('禁用创建回测请求的自动重试和全局加载', () => {
    quantResearchApi.createBacktest('research-run-1')

    expect(ApiClient.post).toHaveBeenCalledWith(
      '/api/quant-research/backtests',
      { research_run_id: 'research-run-1' },
      { retryCount: 0, showLoading: false }
    )
  })
})
