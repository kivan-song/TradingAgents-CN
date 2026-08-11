# 量化研究回测任务修复实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复回测创建响应、数据版本诊断和上海时区显示问题。

**Architecture:** 后端保持 MongoDB 内部使用 UTC 兼容的带时区时间，创建任务响应移除数据库内部 `_id`。行情版本校验输出结构化状态和原因，任务失败时保留原因；前端只负责按 `Asia/Shanghai` 展示 API 时间。

**Tech Stack:** FastAPI、Motor/MongoDB、pytest、Vue 3、TypeScript、Vitest。

## Global Constraints

- 所有新增用户可见文本和提交信息使用中文。
- 不绕过行情版本可信度校验。
- 生产代码必须先有失败测试，再实现。

---

### Task 1: 修复回测创建响应的 MongoDB ObjectId

**Files:**
- Modify: `app/services/quant_research/backtest_run_service.py:76-80`
- Test: `tests/services/test_quant_research_backtest_run_service.py`

- [ ] 写测试：让 Fake Mongo 的 `insert_one` 模拟给文档注入不可序列化的 `_id`，断言 `create_task()` 返回结果不含 `_id`。
- [ ] 运行该测试，确认当前实现因返回 `_id` 失败。
- [ ] 最小修改：插入成功后从返回字典移除 `_id`，不改变数据库中的任务文档。
- [ ] 运行该测试并确认通过。

### Task 2: 增强数据版本校验诊断

**Files:**
- Modify: `app/services/quant_research/backtest_run_service.py:271-294`
- Test: `tests/services/test_quant_research_backtest_run_service.py`

- [ ] 写测试覆盖三种结果：无行情返回 `no_market_data`，有行情但部分没有 `updated_at` 返回 `missing_updated_at`，所有行情有更新时间返回 `verified`。
- [ ] 运行测试，确认新增诊断字段尚不存在而失败。
- [ ] 最小修改：让 `_load_market_data()` 返回 `status` 和 `reason`，`_run_unlocked()` 在拒绝时抛出包含具体原因的中文/稳定错误码信息。
- [ ] 修改既有断言以匹配新的结构后运行回测服务测试。

### Task 3: 统一回测时间为上海时间显示

**Files:**
- Modify: `frontend/src/views/QuantResearch/components/BacktestTaskList.vue:102-103`
- Test: `frontend/src/utils/__tests__/quantResearchBacktest.test.ts` 或新增回测时间测试文件

- [ ] 写测试：给定 `2026-08-11T00:58:11Z`，格式化结果应为上海时间 `2026/08/11 08:58:11`；给定带 `+08:00` 的时间也不得重复偏移。
- [ ] 运行前端测试，确认当前组件的隐式本地时区行为不能满足显式上海时区要求。
- [ ] 最小修改：抽取或复用带 `timeZone: 'Asia/Shanghai'` 的格式化函数，回测任务列表的创建、完成时间和耗时计算使用该函数。
- [ ] 运行相关 Vitest 测试并确认通过。

### Task 4: 全量验证

**Files:**
- No new production files.

- [ ] 运行后端回测相关测试：`pytest tests/services/test_quant_research_backtest_run_service.py tests/routers/test_quant_research.py -q`。
- [ ] 运行前端相关测试和类型检查：`yarn test:unit`（若项目脚本不存在则运行对应 Vitest 命令）以及 `yarn type-check`。
- [ ] 检查 `git diff`，确认没有修改用户无关文件。
