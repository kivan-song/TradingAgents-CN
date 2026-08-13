<template>
  <el-drawer
    :model-value="modelValue"
    title="回测结果"
    size="min(760px, 100%)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="backtest-result-drawer">
      <template v-if="result">
        <el-alert
          v-if="result.warning"
          type="warning"
          :closable="false"
          show-icon
          :title="result.warning"
        />
        <section>
          <h3>净值曲线</h3>
          <BacktestEquityChart :equity-curve="result.equity_curve" />
        </section>
        <section v-for="group in metricGroups" :key="group.title">
          <h3>{{ group.title }}指标</h3>
          <el-descriptions :column="2" border>
            <el-descriptions-item
              v-for="metric in group.items"
              :key="metric.label"
              :label="metric.label"
              >{{ metric.value }}</el-descriptions-item
            >
          </el-descriptions>
        </section>
        <section>
          <h3>信号数据覆盖</h3>
          <el-alert
            v-if="dataGapSummary.gapCount > 0"
            type="warning"
            :closable="false"
            show-icon
            :title="`发现 ${dataGapSummary.gapCount} 个缺口信号日`"
            :description="dataGapDescription"
          />
          <el-descriptions :column="2" border>
            <el-descriptions-item label="缺口信号日">{{ dataGapSummary.gapCount }}</el-descriptions-item>
            <el-descriptions-item label="覆盖率">{{ dataGapSummary.coverage }}</el-descriptions-item>
            <el-descriptions-item label="首个有效信号日">{{ dataGapSummary.firstEffectiveDate }}</el-descriptions-item>
            <el-descriptions-item label="预热天数">{{ formatWholeNumber(result.warmup_days) }}</el-descriptions-item>
            <el-descriptions-item label="有效信号区间" :span="2">{{ effectiveSignalDateRange }}</el-descriptions-item>
          </el-descriptions>
        </section>
        <section>
          <h3>风险诊断</h3>
          <el-alert
            v-if="blockedRiskExitCount > 0"
            type="warning"
            :closable="false"
            show-icon
            :title="`检测到 ${blockedRiskExitCount} 次受阻风险退出`"
            :description="blockedRiskExitDescription"
          />
          <el-descriptions :column="2" border>
            <el-descriptions-item
              v-for="duration in riskLevelDurations"
              :key="duration.label"
              :label="duration.label"
            >
              {{ duration.value }}
            </el-descriptions-item>
          </el-descriptions>
        </section>
        <section>
          <h3>结果来源与复现信息</h3>
          <el-descriptions :column="1" border>
            <el-descriptions-item label="关联研究运行">{{
              displayValue(result.research_run_id)
            }}</el-descriptions-item>
            <el-descriptions-item label="策略版本">{{
              displayValue(result.strategy_version)
            }}</el-descriptions-item>
            <el-descriptions-item label="数据版本">{{
              displayValue(result.data_version)
            }}</el-descriptions-item>
            <el-descriptions-item label="研究区间">{{
              formatDateRange(result.start_date, result.end_date)
            }}</el-descriptions-item>
            <el-descriptions-item label="调仓频率">{{
              displayValue(result.frequency)
            }}</el-descriptions-item>
            <el-descriptions-item label="目标持仓数">{{
              formatWholeNumber(result.definition?.top_n)
            }}</el-descriptions-item>
            <el-descriptions-item label="初始模拟资金">{{
              formatCurrency(result.definition?.initial_cash)
            }}</el-descriptions-item>
            <el-descriptions-item label="市场数据版本">{{
              displayValue(result.market_data_version)
            }}</el-descriptions-item>
            <el-descriptions-item label="回测口径提示">{{
              displayValue(result.warning)
            }}</el-descriptions-item>
            <el-descriptions-item label="公司行为处理">{{
              displayValue(result.corporate_action_mode)
            }}</el-descriptions-item>
            <el-descriptions-item label="执行规则版本">{{
              displayValue(result.execution_rules_version)
            }}</el-descriptions-item>
            <el-descriptions-item label="完成时间">{{
              formatTime(result.finished_at)
            }}</el-descriptions-item>
          </el-descriptions>
        </section>
        <div class="backtest-result-drawer__actions">
          <el-button type="primary" @click="tradeDetailsVisible = true">查看交易明细</el-button>
          <el-button :loading="comparisonLoading" @click="openComparison">对比分析</el-button>
        </div>
      </template>
      <el-empty v-else-if="!loading" description="暂未获取到回测结果" />
    </div>
  </el-drawer>
  <el-dialog
    v-model="tradeDetailsVisible"
    title="交易明细"
    width="min(1100px, 100%)"
    append-to-body
  >
    <BacktestTradeDetails :fills="result?.fills" />
  </el-dialog>
  <el-dialog
    v-model="comparisonVisible"
    title="实验对比分析"
    width="min(1280px, 100%)"
    append-to-body
  >
    <BacktestComparison
      :comparison="comparison"
      :loading="comparisonLoading"
      :unavailable-reason="comparisonUnavailableReason"
    />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  quantResearchApi,
  type BacktestComparisonDetail,
  type BacktestRunDetail
} from '@/api/quantResearch'
import { formatRiskLevelDurations } from '@/utils/backtestComparison'
import {
  buildBacktestMetricGroups,
  formatBacktestCurrency,
  formatBacktestNumber
} from '@/utils/backtestMetrics'
import { formatDataGapSummary } from '@/utils/dataGapDisplay'
import BacktestComparison from './BacktestComparison.vue'
import BacktestEquityChart from './BacktestEquityChart.vue'
import BacktestTradeDetails from './BacktestTradeDetails.vue'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    result: BacktestRunDetail | null
    loading?: boolean
  }>(),
  { loading: false }
)
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
const tradeDetailsVisible = ref(false)
const comparisonVisible = ref(false)
const comparisonLoading = ref(false)
const comparison = ref<BacktestComparisonDetail | null>(null)
const comparisonUnavailableReason = ref('')

const formatCurrency = formatBacktestCurrency
const formatWholeNumber = (value: unknown) => formatBacktestNumber(value, 0)
const formatTime = (value: string | null) =>
  value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '-'
const formatDateRange = (startDate: string | undefined, endDate: string | undefined) =>
  startDate || endDate ? `${startDate || '-'} 至 ${endDate || '-'}` : '-'
const displayValue = (value: unknown) => {
  if (value == null || value === '') return '-'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}
const metricGroups = computed(() => buildBacktestMetricGroups(props.result?.metrics))
const dataGapSummary = computed(() => formatDataGapSummary(props.result ?? {}))
const effectiveSignalDates = computed(() =>
  Array.isArray(props.result?.effective_signal_dates)
    ? props.result.effective_signal_dates
        .filter((date): date is string => typeof date === 'string')
        .map(date => date.trim())
        .filter(Boolean)
    : []
)
const effectiveSignalDateRange = computed(() => {
  const dates = [...effectiveSignalDates.value].sort()
  return dates.length ? formatDateRange(dates[0], dates.at(-1)) : '-'
})
const dataGapDetails = computed(() =>
  Array.isArray(props.result?.data_gaps) ? props.result.data_gaps : []
)
const dataGapDescription = computed(() =>
  dataGapDetails.value
    .map(item => `${displayValue(item.signal_date)}：${formatDataGapReason(item.reason)}`)
    .join('；') || '暂无可用缺口详情'
)
const riskLevelDurations = computed(() =>
  formatRiskLevelDurations(props.result?.metrics?.exposure_days)
)
const blockedRiskExitCount = computed(() => props.result?.metrics?.blocked_risk_exit_count ?? 0)
const blockedRiskExitDescription = computed(() => {
  const reasons = props.result?.metrics?.blocked_risk_exit_reasons
  if (!reasons || !Object.keys(reasons).length) return '请检查回测数据和开盘价后重新运行。'
  return Object.entries(reasons)
    .map(([reason, count]) => `${formatBlockedRiskExitReason(reason)}：${count} 次`)
    .join('；')
})

const formatBlockedRiskExitReason = (reason: string) =>
  (
    ({
      missing_or_invalid_raw_open: '缺失或无效的原始开盘价'
    }) as Record<string, string>
  )[reason] || reason

const formatDataGapReason = (reason: string | undefined) =>
  (
    {
      no_eligible_candidates: '无可用候选',
      snapshot_missing: '缺少因子快照'
    } as Record<string, string>
  )[reason || ''] || '数据不可用'

const openComparison = async () => {
  comparisonVisible.value = true
  comparisonLoading.value = true
  comparison.value = null
  comparisonUnavailableReason.value = ''

  try {
    const response = await quantResearchApi.listBacktests(props.result?.research_run_id || '')
    const backtestIds = Array.from(
      new Set(
        [
          props.result?.backtest_id,
          ...response.data.filter(item => item.status === 'succeeded').map(item => item.backtest_id)
        ].filter((id): id is string => Boolean(id))
      )
    ).slice(0, 10)

    if (backtestIds.length < 2) {
      comparisonUnavailableReason.value = '当前研究运行至少需要两项已完成的回测实验才能进行对比。'
      return
    }

    const comparisonResponse = await quantResearchApi.compareBacktests(backtestIds)
    comparison.value = comparisonResponse.data
    if (!comparisonResponse.success) {
      comparisonUnavailableReason.value = comparisonResponse.message || '加载实验对比失败。'
    }
  } catch (error) {
    comparisonUnavailableReason.value = extractComparisonError(error)
  } finally {
    comparisonLoading.value = false
  }
}

const extractComparisonError = (error: unknown) => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  return '加载实验对比失败，请稍后重试。'
}
</script>

<style scoped lang="scss">
.backtest-result-drawer {
  display: grid;
  gap: 24px;
  min-height: 180px;
}
.backtest-result-drawer h3 {
  margin: 0 0 12px;
  font-size: 16px;
}
.backtest-result-drawer__actions {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
</style>
