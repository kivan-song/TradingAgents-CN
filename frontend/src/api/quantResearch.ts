import { ApiClient } from './request'

export interface QuantResearchDataStatus {
  stock_basic_count: number
  daily_quotes_count: number
  financial_records_count: number
  latest_daily_quote_date: string | null
  latest_financial_announcement_date: string | null
  last_successful_trade_date: string | null
  last_validation_at: string | null
  validation_status: 'pending' | 'passed' | 'failed'
  scheduler_job_id: string
  ready: boolean
  blocking_reasons: string[]
  requirements: Array<{
    id: 'stock_basics' | 'daily_quotes' | 'financial_records'
    ready: boolean
    count: number
  }>
}

export interface QuantCandidate {
  code: string
  name: string
  close: number
  pe: number
  pb: number
  roe: number
  return_20d: number
  return_60d: number
  composite_score: number
}

export interface CandidatePreview {
  signal_date: string
  statistics: {
    snapshot_eligible: number
    universe_eligible: number
    ranked_candidates: number
    snapshot_exclusions: Record<string, number>
    universe_exclusions: Record<string, number>
  }
  candidates: QuantCandidate[]
}

export const quantResearchApi = {
  getStrategy: () => ApiClient.get<Record<string, unknown>>('/api/quant-research/strategy'),
  getDataStatus: () => ApiClient.get<QuantResearchDataStatus>('/api/quant-research/data-status'),
  previewCandidates: (signalDate: string) => ApiClient.post<CandidatePreview>(
    '/api/quant-research/candidate-preview',
    { signal_date: signalDate },
    { showLoading: true },
  ),
}
