export interface QuantResearchInitialLoadOptions<TStrategy, TStatus, TRuns> {
  getStrategy: () => Promise<TStrategy>
  getDataStatus: () => Promise<TStatus>
  listRuns: () => Promise<TRuns>
  onStrategy: (strategy: TStrategy) => void | Promise<void>
  onDataStatus: (status: TStatus) => void | Promise<void>
  onRuns: (runs: TRuns) => void | Promise<void>
}

export const loadQuantResearchInitialData = async <TStrategy, TStatus, TRuns>(
  options: QuantResearchInitialLoadOptions<TStrategy, TStatus, TRuns>
) => {
  await Promise.all([
    options.getStrategy().then(options.onStrategy),
    options.getDataStatus().then(options.onDataStatus),
    options.listRuns().then(options.onRuns)
  ])
}
