<template>
  <el-drawer :model-value="modelValue" title="回测结果" size="min(760px, 100%)" @update:model-value="emit('update:modelValue', $event)">
    <div v-loading="loading" class="backtest-result-drawer">
      <template v-if="result">
        <el-alert v-if="result.warning" type="warning" :closable="false" show-icon :title="result.warning" />
        <section>
          <h3>净值曲线</h3>
          <BacktestEquityChart :equity-curve="result.equity_curve" />
        </section>
        <section>
          <h3>关键指标</h3>
          <el-descriptions :column="2" border>
            <el-descriptions-item v-for="metric in metrics" :key="metric.label" :label="metric.label">{{ metric.value }}</el-descriptions-item>
          </el-descriptions>
        </section>
        <section>
          <h3>结果来源与复现信息</h3>
          <el-descriptions :column="1" border>
            <el-descriptions-item label="关联研究运行">{{ displayValue(result.research_run_id) }}</el-descriptions-item>
            <el-descriptions-item label="策略版本">{{ displayValue(result.strategy_version) }}</el-descriptions-item>
            <el-descriptions-item label="数据版本">{{ displayValue(result.data_version) }}</el-descriptions-item>
            <el-descriptions-item label="研究区间">{{ formatDateRange(result.start_date, result.end_date) }}</el-descriptions-item>
            <el-descriptions-item label="调仓频率">{{ displayValue(result.frequency) }}</el-descriptions-item>
            <el-descriptions-item label="市场数据版本">{{ displayValue(result.market_data_version) }}</el-descriptions-item>
            <el-descriptions-item label="公司行为处理">{{ displayValue(result.corporate_action_mode) }}</el-descriptions-item>
            <el-descriptions-item label="执行规则版本">{{ displayValue(result.execution_rules_version) }}</el-descriptions-item>
            <el-descriptions-item label="完成时间">{{ formatTime(result.finished_at) }}</el-descriptions-item>
          </el-descriptions>
        </section>
        <div class="backtest-result-drawer__actions">
          <el-button type="primary" @click="tradeDetailsVisible = true">查看交易明细</el-button>
          <el-tooltip content="即将提供" placement="top"><span><el-button disabled>对比分析</el-button></span></el-tooltip>
        </div>
      </template>
      <el-empty v-else-if="!loading" description="暂未获取到回测结果" />
    </div>
  </el-drawer>
  <el-dialog v-model="tradeDetailsVisible" title="交易明细" width="min(1100px, 100%)" append-to-body>
    <BacktestTradeDetails :fills="result?.fills" />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { BacktestRunDetail } from '@/api/quantResearch'
import BacktestEquityChart from './BacktestEquityChart.vue'
import BacktestTradeDetails from './BacktestTradeDetails.vue'

const props = withDefaults(defineProps<{
  modelValue: boolean
  result: BacktestRunDetail | null
  loading?: boolean
}>(), { loading: false })
const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()
const tradeDetailsVisible = ref(false)

const formatPercent = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '-' : `${(value * 100).toFixed(2)}%`
const formatNumber = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '-' : value.toLocaleString('zh-CN', { maximumFractionDigits: 4 })
const formatCurrency = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '-' : `¥${value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`
const formatTime = (value: string | null) => value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '-'
const formatDateRange = (startDate: string | undefined, endDate: string | undefined) =>
  startDate || endDate ? `${startDate || '-'} 至 ${endDate || '-'}` : '-'
const displayValue = (value: unknown) => {
  if (value == null || value === '') return '-'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}
const metrics = computed(() => {
  const data = props.result?.metrics
  return [
    { label: '累计收益', value: formatPercent(data?.cumulative_return) },
    { label: '年化收益', value: formatPercent(data?.annualized_return) },
    { label: '最大回撤', value: formatPercent(data?.max_drawdown) },
    { label: '夏普比率', value: formatNumber(data?.sharpe_ratio) },
    { label: '年化波动率', value: formatPercent(data?.annualized_volatility) },
    { label: '换手率', value: formatPercent(data?.turnover) },
    { label: '交易成本', value: formatCurrency(data?.transaction_cost) },
    { label: '成交笔数', value: formatNumber(data?.fill_count) }
  ]
})
</script>

<style scoped lang="scss">
.backtest-result-drawer { display: grid; gap: 24px; min-height: 180px; }
.backtest-result-drawer h3 { margin: 0 0 12px; font-size: 16px; }
.backtest-result-drawer__actions { display: flex; gap: 12px; flex-wrap: wrap; }
</style>
