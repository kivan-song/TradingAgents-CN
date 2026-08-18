<template>
  <section class="backtest-task-list">
    <div class="backtest-task-list__header">
      <div>
        <h3>回测任务 <span v-if="refreshing" data-testid="backtest-refreshing" class="backtest-task-list__refreshing">正在更新</span></h3>
        <p>回测在后台执行，可安全离开当前页面；返回后会自动恢复进度。</p>
      </div>
      <el-button :loading="loading" @click="emit('refresh')">刷新任务</el-button>
    </div>

    <el-empty v-if="!tasks.length && !loading" description="尚无回测任务。研究完成后可运行真实价格回测。" />

    <div v-else class="backtest-task-list__items">
      <article v-for="task in tasks" :key="task.backtest_id" class="backtest-task" :class="`backtest-task--${task.status}`">
        <div class="backtest-task__main">
          <div class="backtest-task__title">
            <el-tag :type="tagType(task.status)">{{ getBacktestTaskViewState(task).statusLabel }}</el-tag>
            <span v-if="task.backtest_id === activeBacktestId" class="backtest-task__active">当前任务</span>
          </div>
          <p class="backtest-task__stage">{{ stageLabel(task.stage) }}</p>
          <el-progress v-if="isActive(task)" :percentage="safeProgress(task.progress_percent)" :stroke-width="10" />
          <p v-if="task.progress_message" class="backtest-task__progress-message">
            {{ task.progress_message }}
          </p>
          <p v-if="hasDetailedProgress(task)" class="backtest-task__progress-detail">
            已完成 {{ task.progress_completed }} / {{ task.progress_total }} 个交易日
            <template v-if="task.progress_current_date"> · 当前 {{ task.progress_current_date }}</template>
          </p>
          <p class="backtest-task__meta">
            创建于 {{ formatTime(task.created_at) }}
            <template v-if="task.finished_at"> · 完成于 {{ formatTime(task.finished_at) }}</template>
            <template v-else-if="task.started_at"> · 已耗时 {{ formatElapsed(task.started_at) }}</template>
          </p>
          <el-alert
            v-if="getBacktestTaskViewState(task).showSafeLeaveHint"
            class="backtest-task__hint"
            type="info"
            :closable="false"
            show-icon
            title="任务正在后台执行，可安全离开；页面会每 3 秒更新一次进度。"
          />
          <el-alert
            v-if="task.status === 'failed' && task.error_summary"
            class="backtest-task__hint"
            type="error"
            :closable="false"
            show-icon
            :title="task.error_summary"
          />
        </div>
        <div class="backtest-task__actions">
          <el-button
            v-if="getBacktestTaskViewState(task).showResultAction"
            type="primary"
            link
            @click="emit('view-result', task.backtest_id)"
          >
            查看结果
          </el-button>
        </div>
      </article>
    </div>

    <el-button type="primary" :loading="creating" :disabled="disableCreate" @click="emit('run')">运行回测</el-button>
  </section>
</template>

<script setup lang="ts">
import type { BacktestRunDetail, BacktestRunStatus } from '@/api/quantResearch'
import { formatBacktestElapsed, formatBacktestTime } from '@/utils/quantResearchBacktest'
import { getBacktestTaskViewState } from '@/utils/backtestTaskViewState'

withDefaults(defineProps<{
  tasks: BacktestRunDetail[]
  activeBacktestId?: string
  loading?: boolean
  refreshing?: boolean
  creating?: boolean
  disableCreate?: boolean
}>(), {
  activeBacktestId: undefined,
  loading: false,
  refreshing: false,
  creating: false,
  disableCreate: false
})

const emit = defineEmits<{
  run: []
  refresh: []
  'view-result': [backtestId: string]
}>()

const isActive = (task: BacktestRunDetail) => task.status === 'queued' || task.status === 'running'
const safeProgress = (value: number) => Math.max(0, Math.min(100, Math.round(value || 0)))
const hasDetailedProgress = (task: BacktestRunDetail) => (
  typeof task.progress_completed === 'number' && typeof task.progress_total === 'number'
)
const formatTime = formatBacktestTime
const formatElapsed = formatBacktestElapsed
const stageLabel = (stage: string) => ({
  queued: '等待执行',
  loading_definition: '加载研究定义',
  loading_targets: '加载信号与持仓目标',
  loading_market_data: '加载市场数据',
  loading_benchmark: '加载风险控制基准',
  computing_backtest: '计算回测结果',
  persisting_result: '保存回测结果',
  completed: '回测完成',
  failed: '回测失败'
} as Record<string, string>)[stage] || stage || '等待执行'
const tagType = (status: BacktestRunStatus): 'success' | 'warning' | 'info' | 'danger' => {
  if (status === 'succeeded') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'cancelled') return 'warning'
  return 'info'
}
</script>

<style scoped lang="scss">
.backtest-task-list { display: grid; gap: 16px; }
.backtest-task-list__header, .backtest-task__title, .backtest-task__actions { display: flex; align-items: center; gap: 8px; }
.backtest-task-list__header { justify-content: space-between; flex-wrap: wrap; }
.backtest-task-list__header h3, .backtest-task-list__header p, .backtest-task__stage, .backtest-task__meta { margin: 0; }
.backtest-task-list__header p, .backtest-task__meta, .backtest-task__progress-detail { color: var(--el-text-color-secondary); font-size: 13px; }
.backtest-task-list__refreshing { color: var(--el-text-color-secondary); font-size: 13px; font-weight: 400; }
.backtest-task-list__items { display: grid; gap: 12px; min-height: 64px; }
.backtest-task { display: flex; justify-content: space-between; gap: 16px; padding: 14px; border: 1px solid var(--el-border-color-lighter); border-radius: 8px; }
.backtest-task--running { border-color: var(--el-color-primary-light-5); }
.backtest-task__main { display: grid; gap: 8px; flex: 1; min-width: 0; }
.backtest-task__stage { font-weight: 600; }
.backtest-task__progress-message { margin: 0; color: var(--el-text-color-primary); font-size: 13px; }
.backtest-task__progress-detail { margin: 0; }
.backtest-task__active { color: var(--el-color-primary); font-size: 13px; }
.backtest-task__hint { margin-top: 2px; }
.backtest-task__actions { align-self: flex-start; }
</style>
