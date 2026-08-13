<template>
  <div class="quant-research-list">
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
              因子与调仓规则固定；持仓数以创建回测参数为准（默认 10 只），初始模拟资金也以创建参数为准。
              策略信息来自后端注册表；防守型组合最多 {{ strategyPositionLimit }} 只，按周频生成信号并在下一交易日开盘执行。
            </p>
            <el-descriptions :column="1" border>
              <el-descriptions-item label="策略版本">{{ strategy.id }}</el-descriptions-item>
              <el-descriptions-item label="持仓上限">最多 {{ strategyPositionLimit }} 只</el-descriptions-item>
              <el-descriptions-item label="调仓">{{ strategy.frequencies.includes('weekly') ? '周频；信号日收盘后计算，下一交易日开盘成交' : '以注册表配置为准' }}</el-descriptions-item>
              <el-descriptions-item label="权重约束">单只不超过 12%，单行业不超过 30%，剩余资金保留为现金</el-descriptions-item>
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
          <el-button v-if="!status?.ready" class="sync-button" type="primary" plain @click="goToSync">
            同步基础资料
          </el-button>
        </el-card>
      </el-col>
    </el-row>

    <el-card header="创建离线研究运行">
      <el-form :model="runForm" inline @submit.prevent="createRun">
        <el-form-item label="开始日期">
          <el-date-picker v-model="runForm.start_date" type="date" value-format="YYYY-MM-DD" :clearable="false" />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker v-model="runForm.end_date" type="date" value-format="YYYY-MM-DD" :clearable="false" />
        </el-form-item>
        <el-form-item label="调仓频率">
          <el-radio-group v-model="runForm.frequency">
            <el-radio v-for="frequency in strategy?.frequencies ?? []" :key="frequency" :value="frequency">
              {{ frequency === 'weekly' ? '周频' : '月频' }}
            </el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="策略版本">
          <el-select v-model="runForm.strategy_version" @change="applyStrategyConstraints">
            <el-option v-for="item in strategyOptions" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标持仓数">
          <el-input-number v-model="runForm.top_n" :min="strategyPositionLimit" :max="strategyPositionLimit" :precision="0" :disabled="Boolean(strategy)" />
        </el-form-item>
        <el-form-item label="初始模拟资金">
          <el-input-number v-model="runForm.initial_cash" :min="1" :precision="0" :step="10000" />
        </el-form-item>
        <el-form-item><el-checkbox v-model="runForm.force_rebuild">强制重建已有快照</el-checkbox></el-form-item>
        <el-form-item>
          <el-button type="primary" :disabled="!canCreateRun" :loading="submittingRun" native-type="submit">
            创建研究运行
          </el-button>
        </el-form-item>
      </el-form>
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="策略版本">{{ strategy?.id || runForm.strategy_version }}</el-descriptions-item>
        <el-descriptions-item label="研究数据源">Tushare（只读）</el-descriptions-item>
      </el-descriptions>
    </el-card>

    <el-card>
      <template #header><div class="card-header"><span>研究运行</span><el-button text @click="loadRuns">刷新列表</el-button></div></template>
      <el-empty v-if="!runs.length && !loadingRuns" description="尚无研究运行；请先创建一个历史区间研究任务。" />
      <el-table v-else v-loading="loadingRuns" :data="runs" stripe>
        <el-table-column label="研究区间" min-width="210">
          <template #default="{ row }">{{ row.start_date }} 至 {{ row.end_date }}</template>
        </el-table-column>
        <el-table-column label="频率" width="100"><template #default="{ row }">{{ row.frequency === 'monthly' ? '月频' : '周频' }}</template></el-table-column>
        <el-table-column label="状态" width="120"><template #default="{ row }"><el-tag :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag></template></el-table-column>
        <el-table-column label="进度" min-width="160"><template #default="{ row }">{{ row.completed_signal_dates }} / {{ row.total_signal_dates }}</template></el-table-column>
        <el-table-column label="创建时间" min-width="180"><template #default="{ row }">{{ formatTime(row.created_at) }}</template></el-table-column>
        <el-table-column label="操作" width="130" fixed="right"><template #default="{ row }"><el-button type="primary" link @click="openDetail(row.run_id)">查看详情</el-button></template></el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { quantResearchApi, type QuantResearchDataStatus, type ResearchRunDetail, type ResearchRunRequest, type ResearchRunStatus, type StrategyDefinition } from '@/api/quantResearch'
import { buildResearchRunDetailRoute } from '@/utils/quantResearchRoutes'

const router = useRouter()
const strategyOptions = ref<StrategyDefinition[]>([])
const strategy = computed(() => strategyOptions.value.find(item => item.id === runForm.value.strategy_version) ?? null)
const status = ref<QuantResearchDataStatus | null>(null)
const runs = ref<ResearchRunDetail[]>([])
const loadingStrategy = ref(false)
const loadingStatus = ref(false)
const loadingRuns = ref(false)
const submittingRun = ref(false)
const runForm = ref<ResearchRunRequest>({
  start_date: '',
  end_date: '',
  frequency: 'weekly',
  strategy_version: 'a_share_defensive_multifactor_v3',
  top_n: 10,
  initial_cash: 100_000,
  force_rebuild: false
})

const strategyPositionLimit = computed(() => strategy.value?.top_n ?? runForm.value.top_n)
const canCreateRun = computed(() => Boolean(status.value?.ready && runForm.value.start_date && runForm.value.end_date && runForm.value.start_date <= runForm.value.end_date))
const statusLabel = (value: ResearchRunStatus) => ({ queued: '排队中', running: '运行中', partial_success: '部分成功', data_unavailable: '数据不可用', succeeded: '已完成', failed: '失败', cancelled: '已取消' })[value]
const statusTagType = (value: ResearchRunStatus): 'success' | 'warning' | 'info' | 'danger' => {
  if (value === 'succeeded') return 'success'
  if (value === 'partial_success' || value === 'data_unavailable') return 'warning'
  if (value === 'failed') return 'danger'
  return 'info'
}
const formatTime = (value?: string | null) => value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '-'
const goToSync = () => router.push('/settings/sync')
const openDetail = (runId: string) => router.push(buildResearchRunDetailRoute(runId))
const applyStrategyConstraints = () => {
  const selected = strategy.value
  if (!selected) return
  runForm.value.frequency = selected.frequencies[0]
  runForm.value.top_n = selected.top_n
}

const loadRuns = async () => {
  loadingRuns.value = true
  try { runs.value = (await quantResearchApi.listResearchRuns()).data } finally { loadingRuns.value = false }
}
const loadInitialData = async () => {
  loadingStrategy.value = true
  loadingStatus.value = true
  try {
    const [strategyResponse, statusResponse] = await Promise.all([quantResearchApi.getStrategies(), quantResearchApi.getDataStatus(), loadRuns()])
    strategyOptions.value = strategyResponse.data
    applyStrategyConstraints()
    status.value = statusResponse.data
    const latestDate = statusResponse.data.latest_daily_quote_date || ''
    runForm.value.start_date = latestDate
    runForm.value.end_date = latestDate
  } finally {
    loadingStrategy.value = false
    loadingStatus.value = false
  }
}
const createRun = async () => {
  if (!canCreateRun.value) return
  submittingRun.value = true
  try {
    const run = (await quantResearchApi.createResearchRun(runForm.value)).data
    ElMessage.success('研究运行已创建，正在后台构建快照。')
    openDetail(run.run_id)
  } finally { submittingRun.value = false }
}

onMounted(() => { void loadInitialData().catch(() => undefined) })
</script>

<style scoped lang="scss">
.quant-research-list { display: grid; gap: 16px; }
.page-header, .card-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.page-header h1 { margin: 0; font-size: 24px; }
.page-header p { margin: 6px 0 0; color: var(--el-text-color-secondary); }
.overview-row :deep(.el-card) { height: 100%; }
.status-details { display: grid; gap: 4px; color: var(--el-text-color-secondary); text-align: left; }
.sync-button { margin-top: 16px; }
</style>
