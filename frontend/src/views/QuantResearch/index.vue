<template>
  <div class="quant-research">
    <div class="page-header">
      <div>
        <h1>策略研究</h1>
        <p>沪深主板多因子研究与模拟交易准备区，不会执行真实买卖。</p>
      </div>
      <el-tag type="warning" effect="plain">研究 / 模拟</el-tag>
    </div>

    <el-alert
      title="当前版本用于研究候选股和构建回测基础，不构成投资建议。"
      type="info"
      :closable="false"
      show-icon
    />

    <el-row :gutter="16" class="overview-row">
      <el-col :xs="24" :md="12">
        <el-card v-loading="loadingStrategy" header="固定策略">
          <template v-if="strategy">
            <h3>{{ strategy.name }}</h3>
            <p>初始模拟资金：¥{{ Number(strategy.initial_cash).toLocaleString() }}；目标持仓：{{ strategy.top_n }} 只等权。</p>
            <el-descriptions :column="1" border>
              <el-descriptions-item label="质量">ROE、经营现金流 / 净利润</el-descriptions-item>
              <el-descriptions-item label="估值">PE、PB（越低越好）</el-descriptions-item>
              <el-descriptions-item label="动量">20 日、60 日收益</el-descriptions-item>
              <el-descriptions-item label="调仓">月频 / 周频；信号日收盘后计算，下一交易日成交</el-descriptions-item>
            </el-descriptions>
          </template>
        </el-card>
      </el-col>
      <el-col :xs="24" :md="12">
        <el-card v-loading="loadingStatus" header="数据就绪状态">
          <el-result
            :icon="status?.ready ? 'success' : 'warning'"
            :title="status?.ready ? '基础数据已具备' : '数据尚不完整'"
            :sub-title="status?.ready ? '可以选择调仓日生成候选股。' : '请先同步历史行情和财务数据。'"
          >
            <template #extra>
              <div class="status-details">
                <span>基础资料：{{ status?.stock_basic_count ?? '-' }} 条</span>
                <span>日线：{{ status?.daily_quotes_count ?? '-' }} 条</span>
                <span>财务：{{ status?.financial_records_count ?? '-' }} 条</span>
                <span>最新行情：{{ status?.latest_daily_quote_date || '-' }}</span>
                <span>最新财报公告：{{ status?.latest_financial_announcement_date || '-' }}</span>
              </div>
            </template>
          </el-result>
          <el-divider>研究所需数据</el-divider>
          <div class="requirement-list">
            <div v-for="requirement in status?.requirements || []" :key="requirement.id" class="requirement-row">
              <span>{{ requirementLabel(requirement.id) }}</span>
              <el-tag :type="requirement.ready ? 'success' : 'danger'">
                {{ requirement.ready ? `已就绪（${requirement.count} 条）` : '待同步' }}
              </el-tag>
            </div>
          </div>
          <el-button v-if="!status?.ready" class="sync-button" type="primary" plain @click="goToSync">
            同步基础资料
          </el-button>
        </el-card>
      </el-col>
    </el-row>

    <el-card class="sync-card" header="补齐研究行情与估值">
      <p class="sync-description">
        此处只补研究所需的历史日线与同期 PE/PB。请先执行第 1 步，待后台完成后再执行第 2 步；基础资料和财务指标仍需分别在同步中心处理。
      </p>
      <div class="sync-toolbar">
        <el-date-picker
          v-model="syncRange"
          type="daterange"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          value-format="YYYY-MM-DD"
          :clearable="false"
        />
        <el-button type="primary" :loading="syncingQuotes" @click="startQuoteSync">
          1. 同步历史日线（Tushare）
        </el-button>
        <el-button :loading="syncingValuations" :disabled="!syncRange?.length" @click="startValuationSync">
          2. 回填同期 PE/PB（Tushare）
        </el-button>
      </div>
    </el-card>

    <el-card class="preview-card" header="候选股预览">
      <div class="preview-toolbar">
        <span>信号日</span>
        <el-date-picker v-model="signalDate" type="date" value-format="YYYY-MM-DD" :clearable="false" />
        <el-button type="primary" :disabled="!signalDate || !status?.ready" @click="loadPreview">
          生成候选股
        </el-button>
      </div>

      <template v-if="preview">
        <el-descriptions :column="3" border class="preview-summary">
          <el-descriptions-item label="快照可用">{{ preview.statistics.snapshot_eligible }}</el-descriptions-item>
          <el-descriptions-item label="股票池可用">{{ preview.statistics.universe_eligible }}</el-descriptions-item>
          <el-descriptions-item label="最终候选">{{ preview.statistics.ranked_candidates }}</el-descriptions-item>
        </el-descriptions>
        <el-table :data="preview.candidates" stripe empty-text="该日期没有足够完整的可用数据">
          <el-table-column type="index" label="#" width="56" />
          <el-table-column prop="code" label="代码" width="100" />
          <el-table-column prop="name" label="名称" min-width="120" />
          <el-table-column prop="composite_score" label="综合得分" align="right">
            <template #default="{ row }">{{ row.composite_score.toFixed(2) }}</template>
          </el-table-column>
          <el-table-column prop="close" label="收盘价" align="right">
            <template #default="{ row }">¥{{ row.close.toFixed(2) }}</template>
          </el-table-column>
          <el-table-column prop="roe" label="ROE" align="right">
            <template #default="{ row }">{{ row.roe.toFixed(2) }}%</template>
          </el-table-column>
          <el-table-column prop="pe" label="PE" align="right" />
          <el-table-column prop="pb" label="PB" align="right" />
          <el-table-column prop="return_20d" label="20日收益" align="right">
            <template #default="{ row }">{{ row.return_20d.toFixed(2) }}%</template>
          </el-table-column>
          <el-table-column prop="return_60d" label="60日收益" align="right">
            <template #default="{ row }">{{ row.return_60d.toFixed(2) }}%</template>
          </el-table-column>
        </el-table>
      </template>
      <el-empty v-else description="选择一个有完整历史数据的交易日，查看当日可见的候选股。" />
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { quantResearchApi, type CandidatePreview, type QuantResearchDataStatus } from '@/api/quantResearch'

const strategy = ref<Record<string, any> | null>(null)
const status = ref<QuantResearchDataStatus | null>(null)
const preview = ref<CandidatePreview | null>(null)
const signalDate = ref('')
const syncRange = ref<string[]>([])
const loadingStrategy = ref(false)
const loadingStatus = ref(false)
const syncingQuotes = ref(false)
const syncingValuations = ref(false)
const router = useRouter()

const requirementLabel = (id: string) => ({
  stock_basics: '主板股票基础资料',
  daily_quotes: '历史日线行情与估值',
  financial_records: '带公告日的财务指标',
}[id] || id)

const goToSync = () => router.push('/settings/sync')

const selectedSyncRange = () => {
  if (syncRange.value.length !== 2) {
    ElMessage.warning('请先选择要同步的历史日期范围')
    return null
  }
  return syncRange.value
}

const startQuoteSync = async () => {
  const range = selectedSyncRange()
  if (!range) return
  await ElMessageBox.confirm(
    `将通过 Tushare 同步 ${range[0]} 至 ${range[1]} 的全市场历史日线，任务可能需要较长时间。`,
    '确认启动日线同步',
    { type: 'warning' },
  )
  syncingQuotes.value = true
  try {
    await quantResearchApi.startHistoricalQuoteSync(range[0], range[1])
    ElMessage.success('历史日线同步已在后台启动；完成后再执行 PE/PB 回填')
  } finally {
    syncingQuotes.value = false
  }
}

const startValuationSync = async () => {
  const range = selectedSyncRange()
  if (!range) return
  await ElMessageBox.confirm(
    `将通过 Tushare 回填 ${range[0]} 至 ${range[1]} 的 PE/PB；请确认对应日线已同步完成。`,
    '确认启动估值回填',
    { type: 'warning' },
  )
  syncingValuations.value = true
  try {
    await quantResearchApi.startHistoricalValuationSync(range[0], range[1])
    ElMessage.success('PE/PB 回填已在后台启动；稍后刷新数据就绪状态')
  } finally {
    syncingValuations.value = false
  }
}

const loadInitialData = async () => {
  loadingStrategy.value = true
  loadingStatus.value = true
  try {
    const [strategyResponse, statusResponse] = await Promise.all([
      quantResearchApi.getStrategy(),
      quantResearchApi.getDataStatus(),
    ])
    strategy.value = strategyResponse.data
    status.value = statusResponse.data
    signalDate.value = statusResponse.data.latest_daily_quote_date || ''
  } finally {
    loadingStrategy.value = false
    loadingStatus.value = false
  }
}

const loadPreview = async () => {
  if (!signalDate.value) return
  const response = await quantResearchApi.previewCandidates(signalDate.value)
  preview.value = response.data
  if (!preview.value.candidates.length) {
    ElMessage.info('该日期没有满足全部因子要求的候选股，请检查数据状态。')
  }
}

onMounted(loadInitialData)
</script>

<style scoped lang="scss">
.quant-research { display: grid; gap: 16px; }
.page-header { display: flex; align-items: center; justify-content: space-between; }
.page-header h1 { margin: 0; font-size: 24px; }
.page-header p { margin: 6px 0 0; color: var(--el-text-color-secondary); }
.overview-row { margin-top: 0; }
.overview-row :deep(.el-card) { height: 100%; }
.status-details { display: grid; gap: 4px; color: var(--el-text-color-secondary); text-align: left; }
.requirement-list { display: grid; gap: 8px; }
.requirement-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.sync-button { margin-top: 16px; }
.sync-card { margin-top: 16px; }
.sync-description { margin: 0 0 12px; color: var(--el-text-color-secondary); }
.sync-toolbar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.preview-card { min-height: 360px; }
.preview-toolbar { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
.preview-summary { margin-bottom: 16px; }
@media (max-width: 767px) { .page-header { align-items: flex-start; gap: 12px; } }
</style>
