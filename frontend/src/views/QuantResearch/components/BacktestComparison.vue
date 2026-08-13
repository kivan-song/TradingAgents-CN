<template>
  <section v-loading="loading" class="backtest-comparison">
    <template v-if="comparison">
      <el-alert
        :type="comparison.comparable ? 'info' : 'warning'"
        :closable="false"
        show-icon
        :title="
          comparison.comparable
            ? '实验口径一致，可横向比较。'
            : '实验口径不一致，以下指标仅供参考。'
        "
        :description="incomparableReasonText"
      />

      <p class="backtest-comparison__target">
        达标目标：年化收益不低于
        {{ formatPercent(comparison.target.annualized_return) }}，最大回撤不低于
        {{ formatPercent(comparison.target.max_drawdown) }}。
      </p>

      <el-table :data="displayRows" border stripe>
        <el-table-column prop="experimentGroup" label="实验组" min-width="118" />
        <el-table-column prop="annualizedReturn" label="收益" min-width="96" />
        <el-table-column prop="maxDrawdown" label="回撤" min-width="96" />
        <el-table-column prop="sharpeRatio" label="夏普" min-width="82" />
        <el-table-column prop="calmarRatio" label="Calmar" min-width="88" />
        <el-table-column prop="turnover" label="换手" min-width="96" />
        <el-table-column prop="transactionCost" label="成本" min-width="104" />
        <el-table-column prop="averageExposure" label="平均仓位" min-width="104" />
        <el-table-column label="是否同时达标" min-width="124">
          <template #default="{ row }">
            <el-tag :type="row.meetsBothTargets ? 'success' : 'info'">
              {{ row.targetStatus }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>

      <p class="backtest-comparison__matrix">
        稳定性矩阵：持仓数 {{ comparison.stability_matrix.position_counts.join(' / ') }}；
        回撤阈值偏移
        {{
          comparison.stability_matrix.drawdown_threshold_offsets.map(formatPercent).join(' / ')
        }}； 目标波动率
        {{ comparison.stability_matrix.target_volatilities.map(formatPercent).join(' / ') }}；主参数：持仓数
        {{ comparison.stability_matrix.main_parameters.top_n ?? '未提供' }}，目标波动率
        {{ formatMainTargetVolatility(comparison.stability_matrix.main_parameters.target_volatility) }}。
      </p>
    </template>

    <el-empty v-else-if="!loading" :description="emptyDescription" />
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { BacktestComparisonDetail } from '@/api/quantResearch'
import {
  buildComparisonDisplayRows,
  formatIncomparableReason,
  formatMainTargetVolatility
} from '@/utils/backtestComparison'
import { formatBacktestPercent } from '@/utils/backtestMetrics'

const props = withDefaults(
  defineProps<{
    comparison: BacktestComparisonDetail | null
    loading?: boolean
    unavailableReason?: string
  }>(),
  {
    loading: false,
    unavailableReason: ''
  }
)

const formatPercent = formatBacktestPercent
const emptyDescription = computed(() => props.unavailableReason || '尚无可比较的回测实验。')
const incomparableReasonText = computed(() => {
  if (!props.comparison || props.comparison.comparable) return ''
  if (!props.comparison.incomparable_reasons.length) return '请核对实验的回测口径。'
  return props.comparison.incomparable_reasons.map(formatIncomparableReason).join('；')
})

const displayRows = computed(() => buildComparisonDisplayRows(props.comparison?.rows ?? []))
</script>

<style scoped lang="scss">
.backtest-comparison {
  display: grid;
  gap: 16px;
  min-height: 180px;
}
.backtest-comparison__target,
.backtest-comparison__matrix {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-size: 13px;
  line-height: 1.6;
}
</style>
