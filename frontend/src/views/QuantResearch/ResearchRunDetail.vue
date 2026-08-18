<template>
  <div class="quant-research-detail">
    <div class="page-header">
      <div>
        <el-button text @click="goBack">返回研究列表</el-button>
        <h1>研究运行详情</h1>
        <p v-if="currentRun">{{ currentRun.start_date }} 至 {{ currentRun.end_date }} · {{ currentRun.frequency === 'monthly' ? '月频' : '周频' }}</p>
      </div>
      <el-button :loading="loadingRun" @click="() => { void loadRun() }">刷新</el-button>
    </div>

    <el-result v-if="loadError" icon="error" title="无法打开研究运行" :sub-title="loadError">
      <template #extra><el-button type="primary" @click="goBack">返回研究列表</el-button></template>
    </el-result>

    <template v-else-if="currentRun">
      <el-card class="run-card" header="研究运行进度">
        <div class="run-status-line">
          <el-tag :type="statusTagType(currentRun.status)">{{ statusLabel(currentRun.status) }}</el-tag>
          <span>阶段：{{ stageLabel(currentRun.stage) }}</span>
          <span>数据版本：{{ currentRun.data_version }}</span>
          <span>股票池口径：{{ currentRun.universe_mode }}</span>
        </div>
        <el-progress :percentage="progressPercent" :status="progressStatus" :stroke-width="14" />
        <el-descriptions :column="3" border class="run-details">
          <el-descriptions-item label="完成 / 总数">{{ currentRun.completed_signal_dates }} / {{ currentRun.total_signal_dates }}</el-descriptions-item>
          <el-descriptions-item label="成功 / 失败 / 跳过 / 数据不可用 / 待处理">{{ runCounters.completed }} / {{ runCounters.failed }} / {{ runCounters.skipped }} / {{ runCounters.unavailable }} / {{ runCounters.pending }}</el-descriptions-item>
          <el-descriptions-item label="当前信号日">{{ currentRun.current_signal_date || '-' }}</el-descriptions-item>
          <el-descriptions-item label="最近心跳">{{ formatTime(currentRun.heartbeat_at) }}</el-descriptions-item>
          <el-descriptions-item label="预计剩余时间">{{ estimatedRemaining }}</el-descriptions-item>
          <el-descriptions-item label="错误">{{ currentRun.error_summary || latestFailedError || '-' }}</el-descriptions-item>
        </el-descriptions>
        <el-alert
          v-if="dataUnavailableSignalDates.length"
          class="data-gap-alert"
          type="warning"
          :closable="false"
          show-icon
          :title="`有 ${dataUnavailableSignalDates.length} 个信号日未生成快照`"
          :description="dataUnavailableSignalDateList"
        />
        <div class="run-actions">
          <el-button v-if="canResume" type="primary" @click="resumeRun">恢复</el-button>
          <el-button v-if="canCancel" type="danger" plain @click="cancelRun">取消</el-button>
        </div>
      </el-card>

      <el-card class="backtest-card" header="真实价格回测">
        <el-alert title="成交使用下一交易日原始开盘价；持仓期净值按前复权总收益链计量，不提供逐笔分红流水。历史任务以结果中的口径提示和公司行为处理字段为准；回测口径详见结果。" type="warning" :closable="false" show-icon />
        <BacktestTaskList
          class="backtest-task-list"
          :task="currentBacktest"
          :loading="loadingBacktests"
          :refreshing="refreshingBacktests"
          :creating="creatingBacktest"
          :disable-create="backtestCreateDisabled"
          @run="createBacktest"
          @refresh="() => loadBacktests('manual')"
          @view-result="openBacktestResult"
        />
      </el-card>

      <el-card class="snapshot-card" header="候选股快照">
        <div class="preview-toolbar">
          <span>已构建信号日</span>
          <el-date-picker v-model="signalDate" type="date" value-format="YYYY-MM-DD" :clearable="false" :disabled="!snapshotDates.length" :disabled-date="isSnapshotDateDisabled" placeholder="请选择已构建日期" />
          <el-button type="primary" :disabled="!signalDate || !snapshotDates.length" @click="loadSnapshots">查看候选股快照</el-button>
        </div>
        <p class="snapshot-hint">仅可选择已构建的信号日；查看结果只读取离线快照，不会触发因子计算。</p>
        <template v-if="snapshotResult">
          <el-descriptions :column="3" border class="preview-summary">
            <el-descriptions-item label="信号日">{{ snapshotResult.signal_date }}</el-descriptions-item>
            <el-descriptions-item label="候选数量">{{ snapshotResult.candidates.length }}</el-descriptions-item>
            <el-descriptions-item label="股票池口径">{{ snapshotResult.candidates[0]?.universe_mode || '-' }}</el-descriptions-item>
          </el-descriptions>
          <el-table :data="snapshotResult.candidates" stripe empty-text="该日期没有可用候选股快照">
            <el-table-column prop="rank" label="排名" width="72" />
            <el-table-column prop="symbol" label="代码" min-width="130" />
            <el-table-column label="因子得分" min-width="280"><template #default="{ row }"><div class="factor-scores"><el-tag v-for="(score, name) in row.factor_scores" :key="name" size="small">{{ factorLabel(name) }}：{{ Number(score).toFixed(2) }}</el-tag></div></template></el-table-column>
            <el-table-column prop="planned_execution_date" label="计划成交日期" min-width="120" />
            <el-table-column prop="universe_mode" label="股票池口径" min-width="130" />
          </el-table>
        </template>
        <el-empty v-else description="请选择一个已构建的信号日，查看其持久化候选股快照。" />
      </el-card>

      <BacktestResultDrawer v-model="resultDrawerVisible" :result="backtestResult" :loading="loadingBacktestResult" />
    </template>

    <el-skeleton v-else :rows="8" animated />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { quantResearchApi, type BacktestRunDetail, type FactorSnapshotResult, type ResearchRunDetail } from '@/api/quantResearch'
import BacktestResultDrawer from './components/BacktestResultDrawer.vue'
import BacktestTaskList from './components/BacktestTaskList.vue'
import { getBacktestAutoOpenState, getBacktestRecoveryState, getCurrentBacktestTask } from '@/utils/quantResearchBacktest'
import { getResearchRunCounters, getResearchRunProgressPercent } from '@/utils/quantResearchProgress'
import { createBacktestPollingScheduler, type BacktestPollingScheduler } from '@/utils/backtestPolling'
import { formatDataUnavailableSignalDate } from '@/utils/dataGapDisplay'

const props = defineProps<{ runId: string }>()
const router = useRouter()
const currentRun = ref<ResearchRunDetail | null>(null)
const snapshotDates = ref<string[]>([])
const signalDate = ref('')
const snapshotResult = ref<FactorSnapshotResult | null>(null)
const loadingRun = ref(false)
const loadError = ref('')
const creatingBacktest = ref(false)
const loadingBacktests = ref(false)
const refreshingBacktests = ref(false)
const backtestTasks = ref<BacktestRunDetail[]>([])
const currentBacktest = computed(() => getCurrentBacktestTask(backtestTasks.value))
const activeBacktestId = ref<string>()
const resultBacktestId = ref<string>()
const resultDrawerVisible = ref(false)
const loadingBacktestResult = ref(false)
const backtestResult = ref<BacktestRunDetail | null>(null)
let pollingTimer: ReturnType<typeof setInterval> | undefined
let backtestPollingScheduler: BacktestPollingScheduler | undefined
let loadingBacktestResultId: string | undefined
let backtestRequestGeneration = 0
let isBacktestViewMounted = false
let backtestListRequestGeneration: number | undefined
let backtestResultRequestGeneration = 0
let createBacktestRequestGeneration = 0
const automaticallyOpenedBacktestIds = new Set<string>()

const activeStatuses: ResearchRunDetail['status'][] = ['queued', 'running']
const runCounters = computed(() => getResearchRunCounters(currentRun.value))
const progressPercent = computed(() => getResearchRunProgressPercent(currentRun.value))
const progressStatus = computed(() => currentRun.value?.status === 'failed' ? 'exception' : currentRun.value?.status === 'cancelled' ? 'warning' : currentRun.value?.status === 'succeeded' ? 'success' : undefined)
const canResume = computed(() => ['failed', 'partial_success', 'cancelled'].includes(currentRun.value?.status || ''))
const canCancel = computed(() => activeStatuses.includes(currentRun.value?.status || 'cancelled'))
const latestFailedError = computed(() => currentRun.value?.failed_signal_dates?.at(-1)?.error || '')
const dataUnavailableSignalDates = computed(() =>
  Array.isArray(currentRun.value?.data_unavailable_signal_dates)
    ? currentRun.value.data_unavailable_signal_dates
    : []
)
const dataUnavailableSignalDateList = computed(() =>
  dataUnavailableSignalDates.value
    .map(formatDataUnavailableSignalDate)
    .join('、') || '暂无可用日期信息'
)
const isBacktestActive = (task: BacktestRunDetail | undefined) => task?.status === 'queued' || task?.status === 'running'
const backtestCreateDisabled = computed(() =>
  creatingBacktest.value ||
  !['succeeded', 'partial_success'].includes(currentRun.value?.status || '') ||
  isBacktestActive(currentBacktest.value)
)
const estimatedRemaining = computed(() => {
  const run = currentRun.value
  if (!run || run.completed_signal_dates <= 0 || !run.total_signal_dates || !run.created_at) return '暂无足够进度估算'
  const elapsed = Date.now() - new Date(run.created_at).getTime()
  return `约 ${Math.ceil(Math.max(0, elapsed / run.completed_signal_dates * runCounters.value.pending) / 60000)} 分钟（按当前平均耗时）`
})
const statusLabel = (value: ResearchRunDetail['status']) => ({ queued: '排队中', running: '运行中', partial_success: '部分成功', data_unavailable: '数据不可用', succeeded: '已完成', failed: '失败', cancelled: '已取消' })[value]
const statusTagType = (value: ResearchRunDetail['status']): 'success' | 'warning' | 'info' | 'danger' => {
  if (value === 'succeeded') return 'success'
  if (value === 'partial_success' || value === 'data_unavailable') return 'warning'
  if (value === 'failed') return 'danger'
  return 'info'
}
const stageLabel = (value: string) => ({ planning: '规划日期', loading_data: '加载点时数据', calculating_factors: '计算因子', writing_snapshots: '写入快照', summarizing: '汇总结算' } as Record<string, string>)[value] || value
const factorLabel = (value: string | number) => ({ quality_score: '质量', value_score: '估值', momentum_score: '动量', composite_score: '综合' } as Record<string, string>)[String(value)] || String(value)
const formatTime = (value: string | null | undefined) => value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '-'
const goBack = () => router.push({ name: 'QuantResearchHome' })
const stopPolling = () => { if (pollingTimer) { clearInterval(pollingTimer); pollingTimer = undefined } }
const startPolling = () => { stopPolling(); if (currentRun.value && activeStatuses.includes(currentRun.value.status)) pollingTimer = setInterval(() => { void loadRun(false) }, 3000) }
const stopBacktestPolling = () => {
  backtestPollingScheduler?.stop()
  backtestPollingScheduler = undefined
}
const startBacktestPolling = () => {
  if (!activeBacktestId.value || backtestPollingScheduler) return
  backtestPollingScheduler = createBacktestPollingScheduler({
    request: () => loadBacktests('polling'),
    intervalMs: 3000
  })
  backtestPollingScheduler.start()
}
const applyBacktestRecoveryState = () => {
  const previousActiveBacktestId = activeBacktestId.value
  const recovery = getBacktestRecoveryState(backtestTasks.value)
  activeBacktestId.value = recovery.activeBacktestId
  resultBacktestId.value = recovery.resultBacktestId
  if (recovery.shouldPoll) startBacktestPolling()
  else stopBacktestPolling()

  const autoOpenState = getBacktestAutoOpenState(
    backtestTasks.value,
    previousActiveBacktestId,
    automaticallyOpenedBacktestIds
  )
  if (autoOpenState.backtestId) {
    void openBacktestResult(autoOpenState.backtestId, {
      automatic: true,
      notifyCompletion: autoOpenState.shouldNotifyCompletion
    })
  }
}
const loadBacktests = async (mode: 'initial' | 'manual' | 'polling') => {
  if (!props.runId || backtestListRequestGeneration !== undefined) return
  const requestRunId = props.runId
  const requestGeneration = backtestRequestGeneration
  backtestListRequestGeneration = requestGeneration
  const isCurrentRequest = () =>
    isBacktestViewMounted &&
    requestGeneration === backtestRequestGeneration &&
    props.runId === requestRunId
  if (mode === 'polling') refreshingBacktests.value = true
  else loadingBacktests.value = true
  try {
    const response = await quantResearchApi.listBacktests(requestRunId)
    if (!isCurrentRequest()) return
    backtestTasks.value = response.data
    applyBacktestRecoveryState()
  } catch (_error) {
    if (!isCurrentRequest()) return
    ElMessage.error('回测状态加载失败，请稍后刷新重试。')
  } finally {
    if (requestGeneration === backtestRequestGeneration && props.runId === requestRunId) {
      if (mode === 'polling') refreshingBacktests.value = false
      else loadingBacktests.value = false
    }
    if (backtestListRequestGeneration === requestGeneration) backtestListRequestGeneration = undefined
  }
}
const upsertBacktestTask = (task: BacktestRunDetail) => {
  const existingIndex = backtestTasks.value.findIndex(({ backtest_id }) => backtest_id === task.backtest_id)
  if (existingIndex >= 0) backtestTasks.value.splice(existingIndex, 1, task)
  else backtestTasks.value.unshift(task)
  backtestTasks.value.sort((left, right) => new Date(right.created_at).getTime() - new Date(left.created_at).getTime())
  applyBacktestRecoveryState()
}
const refreshSnapshotDates = async () => {
  if (!currentRun.value?.strategy_version || !currentRun.value.data_version) return
  const response = await quantResearchApi.getSnapshotDates(currentRun.value.strategy_version, currentRun.value.data_version)
  snapshotDates.value = response.data.signal_dates
  if (!snapshotDates.value.includes(signalDate.value)) { signalDate.value = ''; snapshotResult.value = null }
}
const loadRun = async (refreshBacktests = true) => {
  if (!props.runId) { loadError.value = '未提供有效的研究运行 ID。'; return }
  loadingRun.value = true
  loadError.value = ''
  try {
    currentRun.value = (await quantResearchApi.getResearchRun(props.runId)).data
    await refreshSnapshotDates()
    if (refreshBacktests) void loadBacktests('initial')
    startPolling()
  } catch (_error) {
    currentRun.value = null
    stopPolling()
    stopBacktestPolling()
    loadError.value = '未找到该研究运行，或暂时无法加载。请返回列表后重试。'
  } finally { loadingRun.value = false }
}
const resumeRun = async () => {
  if (!currentRun.value) return
  currentRun.value = (await quantResearchApi.resumeResearchRun(currentRun.value.run_id)).data
  await loadRun()
  ElMessage.success('研究运行已恢复。')
}
const cancelRun = async () => {
  if (!currentRun.value) return
  currentRun.value = (await quantResearchApi.cancelResearchRun(currentRun.value.run_id)).data
  await refreshSnapshotDates()
  stopPolling()
  ElMessage.success('已请求取消研究运行。')
}
const createBacktest = async () => {
  if (!currentRun.value || backtestCreateDisabled.value) return
  const requestRunId = currentRun.value.run_id
  const requestGeneration = ++createBacktestRequestGeneration
  creatingBacktest.value = true
  try {
    const task = (await quantResearchApi.createBacktest(requestRunId)).data
    if (!isBacktestViewMounted || requestGeneration !== createBacktestRequestGeneration || props.runId !== requestRunId) return
    upsertBacktestTask(task)
    ElMessage.success('回测任务已创建，正在后台执行。')
  } catch (error) {
    if (!isBacktestViewMounted || requestGeneration !== createBacktestRequestGeneration || props.runId !== requestRunId) return
    await loadBacktests('manual')
    if (activeBacktestId.value) {
      ElMessage.success('已恢复正在执行的任务。')
    } else {
      const responseStatus = (error as { response?: { status?: number } })?.response?.status
      const errorCode = (error as { code?: string })?.code
      if (responseStatus === 409 || errorCode === 'ECONNABORTED') {
        ElMessage.warning('创建请求未返回结果，已刷新任务列表；请确认任务状态后再操作。')
      } else {
        ElMessage.error('创建回测任务失败，请刷新任务列表后重试。')
      }
    }
  } finally {
    if (requestGeneration === createBacktestRequestGeneration) creatingBacktest.value = false
  }
}
const openBacktestResult = async (
  backtestId: string,
  options: { automatic?: boolean; notifyCompletion?: boolean } = {}
) => {
  if (loadingBacktestResultId === backtestId) return
  if (options.automatic && automaticallyOpenedBacktestIds.has(backtestId)) return

  automaticallyOpenedBacktestIds.add(backtestId)
  resultBacktestId.value = backtestId
  resultDrawerVisible.value = true
  loadingBacktestResult.value = true
  loadingBacktestResultId = backtestId
  const resultRequestGeneration = ++backtestResultRequestGeneration
  const requestRunId = props.runId
  const requestGeneration = backtestRequestGeneration
  const isCurrentRequest = () =>
    isBacktestViewMounted &&
    requestGeneration === backtestRequestGeneration &&
    props.runId === requestRunId &&
    loadingBacktestResultId === backtestId &&
    resultRequestGeneration === backtestResultRequestGeneration
  try {
    const result = (await quantResearchApi.getBacktest(backtestId)).data
    if (!isCurrentRequest()) return
    backtestResult.value = result
    upsertBacktestTask(result)
    if (options.notifyCompletion) ElMessage.success('回测已完成，正在展示最新结果。')
  } catch (_error) {
    if (!isCurrentRequest()) return
    backtestResult.value = null
    ElMessage.error('回测结果加载失败，请稍后重试。')
  } finally {
    if (!isCurrentRequest()) return
    loadingBacktestResult.value = false
    loadingBacktestResultId = undefined
  }
}
const isSnapshotDateDisabled = (value: Date) => !snapshotDates.value.includes(`${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`)
const loadSnapshots = async () => {
  if (!currentRun.value || !signalDate.value || !snapshotDates.value.includes(signalDate.value)) return
  snapshotResult.value = (await quantResearchApi.getSnapshots(currentRun.value.strategy_version, currentRun.value.data_version, signalDate.value)).data
}

watch(() => props.runId, () => {
  backtestRequestGeneration += 1
  createBacktestRequestGeneration += 1
  backtestResultRequestGeneration += 1
  stopBacktestPolling()
  backtestListRequestGeneration = undefined
  loadingBacktests.value = false
  refreshingBacktests.value = false
  creatingBacktest.value = false
  backtestTasks.value = []
  activeBacktestId.value = undefined
  resultBacktestId.value = undefined
  backtestResult.value = null
  resultDrawerVisible.value = false
  loadingBacktestResult.value = false
  loadingBacktestResultId = undefined
  automaticallyOpenedBacktestIds.clear()
  void loadRun()
})
onMounted(() => {
  isBacktestViewMounted = true
  void loadRun()
})
onBeforeUnmount(() => {
  isBacktestViewMounted = false
  backtestRequestGeneration += 1
  createBacktestRequestGeneration += 1
  backtestResultRequestGeneration += 1
  backtestListRequestGeneration = undefined
  stopPolling()
  stopBacktestPolling()
})
</script>

<style scoped lang="scss">
.quant-research-detail { display: grid; gap: 16px; }
.page-header, .run-status-line, .run-actions, .preview-toolbar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.page-header { justify-content: space-between; }
.page-header h1 { margin: 4px 0 0; font-size: 24px; }
.page-header p, .snapshot-hint { margin: 6px 0 0; color: var(--el-text-color-secondary); }
.run-details, .preview-summary, .data-gap-alert { margin-top: 16px; }
.run-actions, .backtest-task-list { margin-top: 16px; }
.factor-scores { display: flex; flex-wrap: wrap; gap: 4px; }
</style>
