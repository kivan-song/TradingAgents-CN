export const buildResearchRunDetailRoute = (runId: string) => {
  if (!runId) {
    throw new Error('研究运行 ID 不能为空')
  }

  return {
    name: 'QuantResearchRunDetail',
    params: { runId }
  }
}
