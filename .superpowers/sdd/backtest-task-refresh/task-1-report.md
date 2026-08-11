# Task 1 完成报告

## 实现内容

- 新增 `createBacktestPollingScheduler(options)`，支持 `start()`、`stop()`、`trigger()` 和只读 `isRunning`。
- `start()` 立即触发一次请求；请求未完成时，重复 `trigger()` 和定时触发都会跳过。
- 请求完成或失败后，按 `intervalMs` 安排下一次请求。
- `stop()` 清理待执行定时器，并阻止进行中的请求完成后继续调度。

## 文件

- `frontend/src/utils/backtestPolling.ts`
- `frontend/src/utils/__tests__/backtestPolling.test.ts`

## TDD RED/GREEN

RED 命令：

```text
cd frontend
npm test -- src/utils/__tests__/backtestPolling.test.ts
```

RED 输出摘要：Vitest 失败，测试文件未执行；无法加载 `../backtestPolling`，原因是生产模块尚不存在。

GREEN 命令：

```text
cd frontend
npm test -- src/utils/__tests__/backtestPolling.test.ts
```

GREEN 输出摘要：`Test Files 1 passed (1)`，`Tests 3 passed (3)`。

## 测试结果

- `npm test -- src/utils/__tests__/backtestPolling.test.ts`：通过，1 个测试文件、3 个测试。
- `npm test -- src/utils/__tests__`：通过，9 个测试文件、38 个测试。
- `npm run type-check`：通过，退出码 0。
- `git diff --check`：通过。

## 自审

- 使用 Vitest fake timers 覆盖未完成请求去重、停止后不再轮询、失败后继续调度。
- 生产代码仅处理任务简报要求的调度、停止和失败恢复行为，新增标识符及测试描述均使用中文或既定英文 API 名称。
- 未修改设计文档、实施计划或其他无关文件。

## Concerns

- npm 命令持续输出现有的 Unknown user config 警告，但不影响测试和类型检查结果。
- 任务简报未要求把该工具接入具体页面，因此本任务仅提供并验证独立调度器。
