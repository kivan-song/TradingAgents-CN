# 回测任务刷新体验优化实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 让回测任务列表在 3 秒后台轮询期间始终可见，并通过串行轮询避免请求重叠。

**Architecture:** 在详情页拆分手动/首次加载与后台刷新状态；任务列表只用手动/首次加载状态控制按钮，不再用后台轮询状态遮挡任务内容。将轮询调度提取为可测试的轻量工具，由详情页在请求完成后安排下一次刷新，并在任务完成或组件卸载时停止。

**Tech Stack:** Vue 3 Composition API、TypeScript、Vitest、Element Plus、Vite。

## Global Constraints

- 所有新增产物、界面文案、代码注释和提交 message 使用中文。
- 不调整后端接口、轮询间隔、回测状态模型、任务排序规则或结果抽屉行为。
- 自动刷新期间不得清空或遮挡已有任务列表。
- 生产代码必须先有能正确失败的测试，再实现最小改动。

---

### Task 1: 增加串行轮询控制工具及单元测试

**Files:**
- Create: `frontend/src/utils/backtestPolling.ts`
- Create: `frontend/src/utils/__tests__/backtestPolling.test.ts`

**Interfaces:**
- Produces `createBacktestPollingScheduler(options)`，提供 `start()`、`stop()`、`trigger()` 和 `isRunning`，其中 `trigger()` 在当前请求未完成时跳过，在请求完成后按指定延迟安排下一次调用。

- [ ] **Step 1: 写出会失败的测试**

在 `frontend/src/utils/__tests__/backtestPolling.test.ts` 使用 Vitest fake timers，覆盖以下行为：

```ts
it('上一次请求未完成时不会并发触发下一次请求', async () => {
  vi.useFakeTimers()
  let resolveRequest!: () => void
  const request = vi.fn(() => new Promise<void>((resolve) => { resolveRequest = resolve }))
  const scheduler = createBacktestPollingScheduler({ request, intervalMs: 3000 })

  scheduler.start()
  scheduler.trigger()
  await vi.advanceTimersByTimeAsync(3000)
  expect(request).toHaveBeenCalledTimes(1)

  resolveRequest()
  await vi.advanceTimersByTimeAsync(0)
  await vi.advanceTimersByTimeAsync(3000)
  expect(request).toHaveBeenCalledTimes(2)
  scheduler.stop()
  vi.useRealTimers()
})

it('停止后不会继续安排轮询', async () => {
  vi.useFakeTimers()
  const request = vi.fn().mockResolvedValue(undefined)
  const scheduler = createBacktestPollingScheduler({ request, intervalMs: 3000 })

  scheduler.start()
  scheduler.trigger()
  await vi.advanceTimersByTimeAsync(0)
  scheduler.stop()
  await vi.advanceTimersByTimeAsync(6000)

  expect(request).toHaveBeenCalledTimes(1)
  vi.useRealTimers()
})
```

测试中补充“请求失败后仍会继续调度”的断言，并在每个测试结束时恢复真实计时器。

- [ ] **Step 2: 运行测试确认按预期失败**

运行：`cd frontend; npm test -- src/utils/__tests__/backtestPolling.test.ts`

预期：测试因 `backtestPolling.ts` 尚不存在或接口不存在而失败；失败原因应是目标行为缺失，而不是测试语法或计时器配置错误。

- [ ] **Step 3: 编写最小实现**

在 `backtestPolling.ts` 定义：

```ts
export interface BacktestPollingSchedulerOptions {
  request: () => Promise<void>
  intervalMs: number
}

export function createBacktestPollingScheduler(options: BacktestPollingSchedulerOptions) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let requestInFlight = false
  let stopped = true

  const schedule = () => {
    if (stopped) return
    timer = setTimeout(() => { void trigger() }, options.intervalMs)
  }

  const trigger = async () => {
    if (stopped || requestInFlight) return
    requestInFlight = true
    try {
      await options.request()
    } finally {
      requestInFlight = false
      schedule()
    }
  }

  return {
    start: () => { stopped = false },
    stop: () => { stopped = true; if (timer) clearTimeout(timer); timer = undefined },
    trigger,
    get isRunning() { return !stopped }
  }
}
```

实现需确保 `stop()` 在请求尚未完成时也能阻止请求完成后的下一次调度；失败由调用方通过请求函数自行处理，但不会打断后续轮询。

- [ ] **Step 4: 运行测试确认通过**

运行：`cd frontend; npm test -- src/utils/__tests__/backtestPolling.test.ts`

预期：新增测试全部通过。

- [ ] **Step 5: 提交本任务**

```bash
git add frontend/src/utils/backtestPolling.ts frontend/src/utils/__tests__/backtestPolling.test.ts
git commit -m "增加回测任务串行轮询控制"
```

### Task 2: 接入详情页并保持列表可见

**Files:**
- Modify: `frontend/src/views/QuantResearch/ResearchRunDetail.vue`
- Modify: `frontend/src/views/QuantResearch/components/BacktestTaskList.vue`

**Interfaces:**
- Consumes `createBacktestPollingScheduler` from Task 1。
- Produces separate `loadingBacktests` and `refreshingBacktests` state；`loadBacktests` 接受 `mode: 'initial' | 'manual' | 'polling'`，后台轮询只更新轻量状态。

- [ ] **Step 1: 先增加组件行为测试所需的最小可观察契约**

在现有 `BacktestTaskList.vue` 中先把 `v-loading="loading"` 从任务项目容器移除，并增加标题区的 `refreshing` 属性和 `data-testid="backtest-refreshing"` 状态节点；在测试中通过渲染快照或组件模板静态断言确认后台状态不会绑定到任务项目容器。若仓库未安装 Vue Test Utils，则使用工具层测试验证调度，使用 `rg` 静态检查确认组件不再包含列表级 `v-loading`。

- [ ] **Step 2: 运行针对性检查确认旧行为仍存在/目标检查失败**

运行：`cd frontend; rg -n 'v-loading="loading"|refreshing' src/views/QuantResearch/components/BacktestTaskList.vue`

预期：在实现前能看到旧的列表级 `v-loading`，作为本次改动的回归基线。

- [ ] **Step 3: 实现状态拆分和串行轮询接入**

在 `ResearchRunDetail.vue` 中：

1. 增加 `const refreshingBacktests = ref(false)`，将 `backtestPollingTimer` 替换为 Task 1 的 scheduler。
2. 将 `loadBacktests(mode = 'manual')` 改为：首次加载/手动刷新设置 `loadingBacktests`，轮询设置 `refreshingBacktests`；请求失败时不改变已有 `backtestTasks`。
3. 将 `startBacktestPolling`、`stopBacktestPolling` 接入 scheduler；仅当 `getBacktestRecoveryState` 返回 `shouldPoll` 时启动。
4. 保持 `applyBacktestRecoveryState`、自动打开结果、任务排序和创建任务逻辑不变。
5. 轮询请求完成后由 scheduler 等待 3000 毫秒再触发下一次，组件卸载时停止 scheduler。
6. 将手动刷新事件绑定为 `loadBacktests('manual')`，首次进入使用 `loadBacktests('initial')`，轮询使用 `loadBacktests('polling')`。

在 `BacktestTaskList.vue` 中：

1. 增加 `refreshing?: boolean` 属性，默认 `false`。
2. 刷新按钮继续绑定 `loading`。
3. 标题区显示 `refreshing` 时的“正在更新”轻量提示。
4. 任务项目容器只保留任务数据渲染，不使用 `v-loading` 遮罩。

- [ ] **Step 4: 运行前端测试和类型检查**

运行：

```bash
cd frontend
npm test
npm run type-check
```

预期：所有 Vitest 测试通过，`vue-tsc --noEmit` 退出码为 0。

- [ ] **Step 5: 提交本任务**

```bash
git add frontend/src/views/QuantResearch/ResearchRunDetail.vue frontend/src/views/QuantResearch/components/BacktestTaskList.vue
git commit -m "优化回测任务列表后台刷新体验"
```

### Task 3: 全量验证并检查需求覆盖

**Files:**
- Modify: 无；仅验证 Task 1 和 Task 2 的变更。

**Interfaces:**
- Consumes：设计文档、Task 1 的轮询测试、Task 2 的页面改动。
- Produces：可复现的测试、类型检查和构建结果。

- [ ] **Step 1: 检查差异和中文产物约束**

运行：`git diff HEAD~2..HEAD --check; git status --short; rg -n "TODO|TBD|待定|待补充" docs/superpowers/plans/2026-08-11-backtest-task-refresh.md`

预期：无空白错误、无未完成占位符；工作区仅包含本任务预期文件或明确记录其他已有改动。

- [ ] **Step 2: 运行完整前端验证**

运行：

```bash
cd frontend
npm test
npm run type-check
npm run build
```

预期：测试、类型检查和生产构建均以退出码 0 完成。

- [ ] **Step 3: 对照验收标准复核**

逐项确认：

- 自动刷新时任务列表 DOM 始终有任务数据，不显示列表级加载遮罩。
- 手动刷新按钮仍显示 loading，且不会清空旧数据。
- 请求未完成时不会启动下一次轮询。
- 请求失败后旧列表保留，后续轮询仍可继续。
- 活动任务完成后定时器被停止。
- 回测恢复、自动打开结果、创建任务行为没有变化。

- [ ] **Step 4: 提交验证结果**

如 Task 3 仅包含验证，不创建空提交；在最终交付中记录实际命令和退出结果。若验证发现问题，先修复并重复对应的 TDD/验证步骤，再报告实际状态。
