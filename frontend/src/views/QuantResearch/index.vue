<template>
  <div class="quant-research">
    <div class="page-header">
      <div>
        <h1>策略研究</h1>
        <p>离线构建历史因子快照；信号日收盘后计算，下一交易日开盘成交。</p>
      </div>
      <el-tag type="warning" effect="plain">研究 / 模拟</el-tag>
    </div>

    <el-alert
      title="候选股来自已持久化的历史快照，不会因查看页面而重新计算。研究结果不构成投资建议。"
      type="info"
      :closable="false"
      show-icon
    />

    <el-row :gutter="16" class="overview-row">
      <el-col :xs="24" :md="12">
        <el-card v-loading="loadingStrategy" header="固定策略">
          <template v-if="strategy">
            <h3>{{ strategy.name }}</h3>
            <p>
              初始模拟资金：¥{{ Number(strategy.initial_cash).toLocaleString() }}；目标持仓：{{
                strategy.top_n
              }}
              只等权。
            </p>
            <el-descriptions :column="1" border>
              <el-descriptions-item label="质量">ROE、经营现金流 / 净利润</el-descriptions-item>
              <el-descriptions-item label="估值">PE、PB（越低越好）</el-descriptions-item>
              <el-descriptions-item label="动量">20 日、60 日收益</el-descriptions-item>
              <el-descriptions-item label="调仓"
                >月频 / 周频；信号日收盘后计算，下一交易日成交</el-descriptions-item
              >
            </el-descriptions>
          </template>
        </el-card>
      </el-col>
      <el-col :xs="24" :md="12">
        <el-card v-loading="loadingStatus" header="数据就绪状态">
          <el-result
            :icon="status?.ready ? 'success' : 'warning'"
            :title="status?.ready ? '基础数据已具备' : '数据尚不完整'"
            :sub-title="status?.ready ? '可创建离线研究运行。' : '请先同步历史行情和财务数据。'"
          >
            <template #extra>
              <div class="status-details">
                <span>基础资料：{{ status?.stock_basic_count ?? '-' }} 条</span>
                <span>日线：{{ status?.daily_quotes_count ?? '-' }} 条</span>
                <span>财务：{{ status?.financial_records_count ?? '-' }} 条</span>
                <span>最新行情：{{ status?.latest_daily_quote_date || '-' }}</span>
                <span>研究数据最近成功日：{{ status?.last_successful_trade_date || '-' }}</span>
              </div>
            </template>
          </el-result>
          <el-button
            v-if="!status?.ready"
            class="sync-button"
            type="primary"
            plain
            @click="goToSync"
            >同步基础资料</el-button
          >
        </el-card>
      </el-col>
    </el-row>

    <el-card class="run-card" header="创建离线研究运行">
      <el-form :model="runForm" inline @submit.prevent="createRun">
        <el-form-item label="开始日期"
          ><el-date-picker
            v-model="runForm.start_date"
            type="date"
            value-format="YYYY-MM-DD"
            :clearable="false"
        /></el-form-item>
        <el-form-item label="结束日期"
          ><el-date-picker
            v-model="runForm.end_date"
            type="date"
            value-format="YYYY-MM-DD"
            :clearable="false"
        /></el-form-item>
        <el-form-item label="调仓频率"
          ><el-radio-group v-model="runForm.frequency"
            ><el-radio value="monthly">月频</el-radio
            ><el-radio value="weekly">周频</el-radio></el-radio-group
          ></el-form-item
        >
        <el-form-item
          ><el-checkbox v-model="runForm.force_rebuild">强制重建已有快照</el-checkbox></el-form-item
        >
        <el-form-item
          ><el-button
            type="primary"
            :disabled="!canCreateRun"
            :loading="submittingRun"
            native-type="submit"
            >创建研究运行</el-button
          ></el-form-item
        >
      </el-form>
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="策略版本"
          >a_share_quality_value_momentum_v1</el-descriptions-item
        >
        <el-descriptions-item label="研究数据源">Tushare（只读）</el-descriptions-item>
      </el-descriptions>
    </el-card>

    <el-card class="run-card" header="研究运行进度">
      <template #header
        ><div class="card-header">
          <span>研究运行进度</span
          ><el-select
            v-if="runs.length"
            v-model="selectedRunId"
            class="run-selector"
            placeholder="选择研究运行"
            @change="selectRun"
            ><el-option
              v-for="run in runs"
              :key="run.run_id"
              :label="runLabel(run)"
              :value="run.run_id"
          /></el-select></div
      ></template>
      <el-empty v-if="!currentRun" description="尚无研究运行；请先创建一个历史区间研究任务。" />
      <template v-else>
        <div class="run-status-line">
          <el-tag :type="statusTagType(currentRun.status)">{{
            statusLabel(currentRun.status)
          }}</el-tag
          ><span>阶段：{{ stageLabel(currentRun.stage) }}</span
          ><span>数据版本：{{ currentRun.data_version }}</span
          ><span>股票池口径：{{ currentRun.universe_mode }}</span>
        </div>
        <el-progress :percentage="progressPercent" :status="progressStatus" :stroke-width="14" />
        <el-descriptions :column="3" border class="run-details">
          <el-descriptions-item label="完成 / 总数"
            >{{ currentRun.completed_signal_dates }} /
            {{ currentRun.total_signal_dates }}</el-descriptions-item
          >
          <el-descriptions-item label="成功 / 失败 / 跳过 / 待处理"
            >{{ runCounters.completed }} / {{ runCounters.failed }} /
            {{ runCounters.skipped }} / {{ runCounters.pending }}</el-descriptions-item
          >
          <el-descriptions-item label="当前信号日">{{
            currentRun.current_signal_date || '-'
          }}</el-descriptions-item>
          <el-descriptions-item label="最近心跳">{{
            formatTime(currentRun.heartbeat_at)
          }}</el-descriptions-item>
          <el-descriptions-item label="预计剩余时间">{{ estimatedRemaining }}</el-descriptions-item>
          <el-descriptions-item label="错误">{{
            currentRun.error_summary || latestFailedError || '-'
          }}</el-descriptions-item>
        </el-descriptions>
        <div class="run-actions">
          <el-button v-if="canResume" type="primary" @click="resumeRun">恢复</el-button
          ><el-button v-if="canCancel" type="danger" plain @click="cancelRun">取消</el-button>
        </div>
      </template>
    </el-card>

    <el-card class="backtest-card" header="真实价格回测">
      <el-alert title="成交使用下一交易日原始开盘价，净值使用原始收盘价；结果不含公司行动调整。" type="warning" :closable="false" show-icon />
      <el-button class="backtest-button" type="primary" :disabled="runningBacktest || !currentRun || !['succeeded', 'partial_success'].includes(currentRun.status)" :loading="runningBacktest" @click="createBacktest">运行回测</el-button>
      <el-descriptions v-if="backtestResult" :column="4" border class="run-details">
        <el-descriptions-item label="累计收益">{{ formatPercent(backtestResult.metrics.cumulative_return) }}</el-descriptions-item>
        <el-descriptions-item label="年化收益">{{ formatPercent(backtestResult.metrics.annualized_return) }}</el-descriptions-item>
        <el-descriptions-item label="最大回撤">{{ formatPercent(backtestResult.metrics.max_drawdown) }}</el-descriptions-item>
        <el-descriptions-item label="夏普">{{ backtestResult.metrics.sharpe_ratio.toFixed(2) }}</el-descriptions-item>
        <el-descriptions-item label="年化波动">{{ formatPercent(backtestResult.metrics.annualized_volatility) }}</el-descriptions-item>
        <el-descriptions-item label="换手">{{ formatPercent(backtestResult.metrics.turnover) }}</el-descriptions-item>
        <el-descriptions-item label="交易成本">¥{{ backtestResult.metrics.transaction_cost.toFixed(2) }}</el-descriptions-item>
        <el-descriptions-item label="成交笔数">{{ backtestResult.metrics.fill_count }}</el-descriptions-item>
      </el-descriptions>
    </el-card>

    <el-card class="snapshot-card" header="候选股快照">
      <div class="preview-toolbar">
        <span>已构建信号日</span>
        <el-date-picker
          v-model="signalDate"
          type="date"
          value-format="YYYY-MM-DD"
          :clearable="false"
          :disabled="!snapshotDates.length"
          :disabled-date="isSnapshotDateDisabled"
          placeholder="请选择已构建日期"
        />
        <el-button type="primary" :disabled="!signalDate || !currentRun" @click="loadSnapshots"
          >查看候选股快照</el-button
        >
      </div>
      <p class="snapshot-hint">
        仅可选择已构建的信号日；查看结果只读取离线快照，不会触发因子计算。
      </p>
      <template v-if="snapshotResult">
        <el-descriptions :column="3" border class="preview-summary"
          ><el-descriptions-item label="信号日">{{
            snapshotResult.signal_date
          }}</el-descriptions-item
          ><el-descriptions-item label="候选数量">{{
            snapshotResult.candidates.length
          }}</el-descriptions-item
          ><el-descriptions-item label="股票池口径">{{
            snapshotResult.candidates[0]?.universe_mode || '-'
          }}</el-descriptions-item></el-descriptions
        >
        <el-table :data="snapshotResult.candidates" stripe empty-text="该日期没有可用候选股快照">
          <el-table-column prop="rank" label="排名" width="72" /><el-table-column
            prop="symbol"
            label="代码"
            min-width="130"
          /><el-table-column label="因子得分" min-width="280"
            ><template #default="{ row }"
              ><div class="factor-scores">
                <el-tag v-for="(score, name) in row.factor_scores" :key="name" size="small"
                  >{{ factorLabel(name) }}：{{ Number(score).toFixed(2) }}</el-tag
                >
              </div></template
            ></el-table-column
          ><el-table-column
            prop="planned_execution_date"
            label="计划成交日"
            min-width="120"
          /><el-table-column prop="universe_mode" label="股票池口径" min-width="130" />
        </el-table>
      </template>
      <el-empty v-else description="请选择一个已构建的信号日，查看其持久化候选股快照。" />
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, type TagProps } from 'element-plus'
import {
  quantResearchApi,
  type FactorSnapshotResult,
  type BacktestResult,
  type QuantResearchDataStatus,
  type ResearchRunDetail,
  type ResearchRunRequest,
  type ResearchRunStatus
} from '@/api/quantResearch'
import { getResearchRunCounters } from '@/utils/quantResearchProgress'
import { loadQuantResearchInitialData } from '@/utils/quantResearchInitialLoad'

const strategy = ref<Record<string, any> | null>(null)
const status = ref<QuantResearchDataStatus | null>(null)
const runs = ref<ResearchRunDetail[]>([])
const currentRun = ref<ResearchRunDetail | null>(null)
const selectedRunId = ref('')
const snapshotDates = ref<string[]>([])
const signalDate = ref('')
const snapshotResult = ref<FactorSnapshotResult | null>(null)
const backtestResult = ref<BacktestResult | null>(null)
const loadingStrategy = ref(false)
const loadingStatus = ref(false)
const submittingRun = ref(false)
const runningBacktest = ref(false)
const runForm = ref<ResearchRunRequest>({
  start_date: '',
  end_date: '',
  frequency: 'monthly',
  force_rebuild: false
})
const router = useRouter()
let pollingTimer: ReturnType<typeof setInterval> | undefined

const activeStatuses: ResearchRunStatus[] = ['queued', 'running']
const canCreateRun = computed(() =>
  Boolean(
    status.value?.ready &&
      runForm.value.start_date &&
      runForm.value.end_date &&
      runForm.value.start_date <= runForm.value.end_date
  )
)
const runCounters = computed(() => getResearchRunCounters(currentRun.value))
const failedCount = computed(() => runCounters.value.failed)
const progressPercent = computed(() =>
  currentRun.value?.total_signal_dates
    ? Math.round(
        ((currentRun.value.completed_signal_dates + failedCount.value) /
          currentRun.value.total_signal_dates) *
          100
      )
    : 0
)
const progressStatus = computed(() =>
  currentRun.value?.status === 'failed'
    ? 'exception'
    : currentRun.value?.status === 'cancelled'
      ? 'warning'
      : currentRun.value?.status === 'succeeded'
        ? 'success'
        : undefined
)
const canResume = computed(() =>
  ['failed', 'partial_success', 'cancelled'].includes(currentRun.value?.status || '')
)
const canCancel = computed(() => activeStatuses.includes(currentRun.value?.status || 'cancelled'))
const latestFailedError = computed(() => {
  const failures = currentRun.value?.failed_signal_dates || []
  return failures[failures.length - 1]?.error || ''
})
const estimatedRemaining = computed(() => {
  const run = currentRun.value
  if (!run || run.completed_signal_dates <= 0 || !run.total_signal_dates || !run.created_at)
    return '暂无足够进度估算'
  const elapsed = Date.now() - new Date(run.created_at).getTime()
  const remaining = runCounters.value.pending
  const milliseconds = Math.max(0, (elapsed / run.completed_signal_dates) * remaining)
  return `约 ${Math.ceil(milliseconds / 60000)} 分钟（按当前平均耗时）`
})

const goToSync = () => router.push('/settings/sync')
const runLabel = (run: ResearchRunDetail) =>
  `${run.start_date} 至 ${run.end_date} · ${statusLabel(run.status)}`
const statusLabel = (value: ResearchRunStatus) =>
  ({
    queued: '排队中',
    running: '运行中',
    partial_success: '部分成功',
    succeeded: '已完成',
    failed: '失败',
    cancelled: '已取消'
  })[value]
const statusTagType = (value: ResearchRunStatus): TagProps['type'] =>
  ({
    queued: 'info',
    running: 'primary',
    partial_success: 'warning',
    succeeded: 'success',
    failed: 'danger',
    cancelled: 'info'
  })[value]
const stageLabel = (value: string) =>
  (
    ({
      planning: '规划日期',
      loading_data: '加载点时数据',
      calculating_factors: '计算因子',
      writing_snapshots: '写入快照',
      summarizing: '汇总结果'
    }) as Record<string, string>
  )[value] || value
const factorLabel = (value: string | number) =>
  (
    ({
      quality_score: '质量',
      value_score: '估值',
      momentum_score: '动量',
      composite_score: '综合'
    }) as Record<string, string>
  )[String(value)] || String(value)
const formatTime = (value: string | null) =>
  value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '-'
const isSnapshotDateDisabled = (value: Date) => {
  const localDate = `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`
  return !snapshotDates.value.includes(localDate)
}

const stopPolling = () => {
  if (pollingTimer) {
    clearInterval(pollingTimer)
    pollingTimer = undefined
  }
}
const startPolling = () => {
  stopPolling()
  if (currentRun.value && activeStatuses.includes(currentRun.value.status))
    pollingTimer = setInterval(refreshCurrentRun, 3000)
}
const refreshCurrentRun = async () => {
  if (!currentRun.value) return
  const response = await quantResearchApi.getResearchRun(currentRun.value.run_id)
  currentRun.value = response.data
  runs.value = runs.value.map(run => (run.run_id === response.data.run_id ? response.data : run))
  if (!activeStatuses.includes(response.data.status)) {
    stopPolling()
    await refreshSnapshotDates()
  }
}
const refreshSnapshotDates = async () => {
  if (!currentRun.value?.strategy_version || !currentRun.value.data_version) return
  const response = await quantResearchApi.getSnapshotDates(
    currentRun.value.strategy_version,
    currentRun.value.data_version
  )
  snapshotDates.value = response.data.signal_dates
  if (!snapshotDates.value.includes(signalDate.value)) {
    signalDate.value = ''
    snapshotResult.value = null
  }
}
const selectRun = async (runId: string) => {
  currentRun.value = runs.value.find(run => run.run_id === runId) || null
  signalDate.value = ''
  snapshotResult.value = null
  await refreshSnapshotDates()
  startPolling()
}
const createRun = async () => {
  if (!canCreateRun.value) return
  submittingRun.value = true
  try {
    const response = await quantResearchApi.createResearchRun(runForm.value)
    runs.value = [response.data, ...runs.value.filter(run => run.run_id !== response.data.run_id)]
    selectedRunId.value = response.data.run_id
    await selectRun(response.data.run_id)
    ElMessage.success('研究运行已创建，将在后台离线构建快照。')
  } finally {
    submittingRun.value = false
  }
}
const createBacktest = async () => {
  if (!currentRun.value) return
  runningBacktest.value = true
  try {
    backtestResult.value = (await quantResearchApi.createBacktest(currentRun.value.run_id)).data
    ElMessage.success('回测完成')
  } finally {
    runningBacktest.value = false
  }
}
const formatPercent = (value: number) => `${(value * 100).toFixed(2)}%`
const resumeRun = async () => {
  if (!currentRun.value) return
  const response = await quantResearchApi.resumeResearchRun(currentRun.value.run_id)
  currentRun.value = response.data
  await refreshCurrentRun()
  startPolling()
  ElMessage.success('研究运行已恢复。')
}
const cancelRun = async () => {
  if (!currentRun.value) return
  const response = await quantResearchApi.cancelResearchRun(currentRun.value.run_id)
  currentRun.value = response.data
  runs.value = runs.value.map(run => (run.run_id === response.data.run_id ? response.data : run))
  stopPolling()
  await refreshSnapshotDates()
  ElMessage.success('已请求取消研究运行。')
}
const loadSnapshots = async () => {
  if (!currentRun.value || !signalDate.value || !snapshotDates.value.includes(signalDate.value))
    return
  const response = await quantResearchApi.getSnapshots(
    currentRun.value.strategy_version,
    currentRun.value.data_version,
    signalDate.value
  )
  snapshotResult.value = response.data
}
const loadInitialData = () => {
  loadingStrategy.value = true
  loadingStatus.value = true
  void loadQuantResearchInitialData({
    getStrategy: async () => {
      try {
        return (await quantResearchApi.getStrategy()).data
      } finally {
        loadingStrategy.value = false
      }
    },
    getDataStatus: async () => {
      try {
        return (await quantResearchApi.getDataStatus()).data
      } finally {
        loadingStatus.value = false
      }
    },
    listRuns: async () => (await quantResearchApi.listResearchRuns()).data,
    onStrategy: strategyData => {
      strategy.value = strategyData
    },
    onDataStatus: statusData => {
      status.value = statusData
      const latestDate = statusData.latest_daily_quote_date || ''
      runForm.value.start_date = latestDate
      runForm.value.end_date = latestDate
    },
    onRuns: async runsData => {
      runs.value = runsData
      if (runs.value[0]) {
        selectedRunId.value = runs.value[0].run_id
        await selectRun(selectedRunId.value)
      }
    }
  }).catch(() => undefined)
}
onMounted(loadInitialData)
onBeforeUnmount(stopPolling)
</script>

<style scoped lang="scss">
.quant-research {
  display: grid;
  gap: 16px;
}
.page-header,
.card-header,
.run-status-line,
.run-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.page-header,
.card-header {
  justify-content: space-between;
}
.page-header h1 {
  margin: 0;
  font-size: 24px;
}
.page-header p,
.snapshot-hint {
  margin: 6px 0 0;
  color: var(--el-text-color-secondary);
}
.overview-row :deep(.el-card) {
  height: 100%;
}
.status-details {
  display: grid;
  gap: 4px;
  color: var(--el-text-color-secondary);
  text-align: left;
}
.sync-button,
.run-actions {
  margin-top: 16px;
}
.run-card,
.snapshot-card,
.backtest-card {
  min-height: 160px;
}
.backtest-button { margin-top: 16px; }
.run-selector {
  min-width: 250px;
}
.run-status-line {
  margin-bottom: 12px;
  color: var(--el-text-color-secondary);
}
.run-details,
.preview-summary {
  margin-top: 16px;
}
.preview-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.factor-scores {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
@media (max-width: 767px) {
  .page-header {
    align-items: flex-start;
  }
  .run-selector {
    width: 100%;
  }
}
</style>
