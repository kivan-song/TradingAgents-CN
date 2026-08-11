# Task 2 实施报告

## 修改文件

- `frontend/src/views/QuantResearch/ResearchRunDetail.vue`
  - 接入 `createBacktestPollingScheduler`，轮询请求完成后等待 3000 毫秒再发起下一次请求。
  - 为首次加载、手动刷新和自动轮询分别传入 `initial`、`manual`、`polling` 模式。
  - 新增 `refreshingBacktests`，自动轮询只更新轻量提示，不再触发列表加载遮罩。
  - 在任务完成、切换 `runId` 或组件卸载时停止回测轮询。
- `frontend/src/views/QuantResearch/components/BacktestTaskList.vue`
  - 新增可选的 `refreshing` 属性，默认值为 `false`。
  - 在标题区显示“正在更新”，保留刷新按钮的 `loading` 状态。
  - 移除任务列表容器的 `v-loading="loading"`，避免轮询期间遮罩现有任务。

## 测试与类型检查

| 命令 | 结果 |
| --- | --- |
| `cd frontend; npm test -- src/utils/__tests__/backtestPolling.test.ts` | 通过，3/3 测试通过。 |
| `cd frontend; npm test` | 通过，10 个测试文件、39/39 测试通过。 |
| `cd frontend; npm run type-check` | 通过，`vue-tsc --noEmit` 退出码为 0。 |

## 自审

- 自动轮询仅在 `getBacktestRecoveryState` 返回 `shouldPoll` 时启动；状态不再需要轮询时立即停止。
- 自动轮询失败时不会写入空数组，因此保留现有 `backtestTasks`，并继续显示错误提示。
- `@refresh`、首次加载和调度器请求分别使用 `manual`、`initial`、`polling` 模式。
- 已确认列表组件不含列表级 `v-loading="loading"`。
- 未修改后端、API 类型、恢复工具、结果抽屉或其他无关文件。

## Concerns

- 测试和类型检查均通过；npm 输出了既有的未知用户配置警告，不影响本任务验证结果。

## 复核修复记录

- 根因：`loadBacktests` 在异步请求返回后无条件提交共享状态；切换 `runId` 或卸载后，旧请求仍可能调用 `applyBacktestRecoveryState` 并重启轮询调度器。
- 修复：为回测请求增加 `runId`、请求代际和组件挂载状态校验；成功、失败及 `finally` 路径均拒绝过期请求，防止旧请求污染新页面或清理新请求状态。
- 验证：`cd frontend; npm test` 通过（10 个测试文件、39/39 测试通过）；`cd frontend; npm run type-check` 通过（退出码 0）。
- 本次未新增组件测试：当前前端测试集中没有该页面的组件测试挂载基础，已按要求运行现有前端全量测试和类型检查。

## 结果请求生命周期修复

- `openBacktestResult` 在请求开始记录 `requestRunId` 与 `requestGeneration`，并复用挂载状态及当前结果请求 ID 作为守卫。
- 仅当前挂载视图、`runId` 未变化且仍是当前结果请求时，才回写 `backtestResult`、调用 `upsertBacktestTask` 和发送完成通知。
- 失败与 `finally` 路径同样受守卫保护；切换 `runId` 时主动重置结果 loading，避免旧请求结束后污染当前 loading 状态。
- 验证：`cd frontend; npm test` 通过（10 个测试文件、39/39 测试通过）；`cd frontend; npm run type-check` 通过（退出码 0）。
