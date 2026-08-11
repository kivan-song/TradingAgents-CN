<template>
  <div class="backtest-equity-chart">
    <v-chart v-if="hasData" class="backtest-equity-chart__canvas" :option="chartOption" autoresize />
    <el-empty v-else description="暂无可展示的净值曲线" :image-size="90" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import VChart from 'vue-echarts'
import type { EChartsOption } from 'echarts'
import { use } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { BacktestRunDetail } from '@/api/quantResearch'

type EquityPoint = NonNullable<BacktestRunDetail['equity_curve']>[number] & { date?: string }

use([LineChart, GridComponent, TooltipComponent, CanvasRenderer])

const props = defineProps<{ equityCurve?: BacktestRunDetail['equity_curve'] | null }>()
const points = computed(() => (props.equityCurve || [])
  .map((point) => point as EquityPoint)
  .filter((point) => (point.trade_date || point.date) && Number.isFinite(Number(point.equity))))
const hasData = computed(() => points.value.length > 0)
const chartOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'axis', valueFormatter: (value) => Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 2 }) },
  grid: { left: 60, right: 24, top: 28, bottom: 36 },
  xAxis: { type: 'category', data: points.value.map((point) => point.trade_date || point.date), boundaryGap: false },
  yAxis: { type: 'value', scale: true, axisLabel: { formatter: (value: number) => value.toLocaleString('zh-CN') } },
  series: [{ type: 'line', smooth: true, showSymbol: false, data: points.value.map((point) => point.equity), areaStyle: { opacity: 0.08 }, lineStyle: { width: 2 } }]
}))
</script>

<style scoped lang="scss">
.backtest-equity-chart { min-height: 260px; }
.backtest-equity-chart__canvas { width: 100%; height: 320px; }
</style>
