<template>
  <div class="backtest-trade-details">
    <el-empty v-if="!fills?.length" description="暂无交易明细" />
    <el-table v-else :data="fills" border stripe max-height="560" class="backtest-trade-details__table">
      <el-table-column
        v-for="column in columns"
        :key="column"
        :prop="column"
        :label="getColumnLabel(column)"
        :min-width="getColumnMinWidth(column)"
      >
        <template #default="{ row }">
          {{ formatBacktestTradeValue(row[column], column) }}
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { formatBacktestTradeValue, getBacktestTradeColumns } from '@/utils/backtestTradeDetails'

const props = defineProps<{
  fills?: Array<Record<string, unknown>> | null
}>()

const columns = computed(() => getBacktestTradeColumns(props.fills || []))

const columnLabels: Record<string, string> = {
  trade_date: '交易日期',
  date: '日期',
  execution_date: '执行日期',
  symbol: '标的',
  code: '代码',
  side: '方向',
  action: '操作',
  direction: '方向',
  quantity: '数量',
  qty: '数量',
  price: '价格',
  amount: '成交金额',
  value: '金额',
  fee: '手续费',
  cost: '成本'
}

const getColumnLabel = (column: string) =>
  columnLabels[column] || column.replace(/_/g, ' ')

const getColumnMinWidth = (column: string) =>
  ['trade_date', 'execution_date', 'symbol', 'code'].includes(column) ? 150 : 110
</script>

<style scoped lang="scss">
.backtest-trade-details { min-height: 180px; }
.backtest-trade-details__table { width: 100%; }
</style>
