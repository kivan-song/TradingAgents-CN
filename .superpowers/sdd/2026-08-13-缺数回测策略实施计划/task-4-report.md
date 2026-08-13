# 任务 4 报告：修复整分支审查发现的缺数回测阻断问题

## 根因

1. `BacktestRunDetail` 未声明后端结果已写入的 `data_gaps`、有效信号日期、覆盖率和预热期字段。FastAPI 的 `response_model` 会按该模型序列化，因此这些字段会被过滤。
2. 防守回测将缺口日期的审计目标（首个有效快照前为现金、其后沿用上一目标）直接传给 `BacktestService.run`。回测引擎会将每一个目标日期都视为调仓信号，导致缺口信号日的下一交易日重新计算股数并可能产生虚假成交。
3. 研究详情页只连接缺口日期，未展示缺口原因及快照/股票池排除统计；原始或未知机器码缺少中文兜底。
4. 研究进度只计入成功、失败和跳过日期，遗漏 `data_unavailable_signal_dates`，因此 `partial_success` 和全缺数运行仍可能显示待处理日期及不足的进度百分比。

## 失败测试（RED）

### 后端响应模型

命令：

```powershell
python -m pytest --import-mode=importlib tests/models/test_quant_research_models.py::test_回测详情序列化保留缺数诊断字段 -q
```

实际结果：失败，`BacktestRunDetail.model_dump()` 缺少 `data_gaps`、`effective_signal_dates`、`signal_date_count`、`effective_signal_count`、`data_coverage`、`warmup_days` 六个字段。

### 缺口执行日成交

命令：

```powershell
python -m pytest --import-mode=importlib tests/services/test_quant_research_backtest_run_service.py::test_v3_backtest_does_not_execute_fills_on_missing_snapshot_signal_date -q
```

实际结果：失败。缺口信号日 `2024-01-02` 的执行日 `2024-01-03` 产生了一笔 `000001` 成交，证明审计目标被误用作执行信号。

### 前端缺口详情

命令：

```powershell
frontend\node_modules\.bin\vitest.cmd run src/utils/__tests__/dataGapDisplay.test.ts
```

实际结果：失败，`formatDataUnavailableSignalDate is not a function`，共 2 个失败用例。

### 前端进度

命令：

```powershell
frontend\node_modules\.bin\vitest.cmd run src/utils/__tests__/quantResearchProgress.test.ts
```

实际结果：失败。部分成功案例返回 `pending: 2` 而非 `0`，全缺数案例返回 `pending: 3` 而非 `0`。补充进度百分比测试后，在实现前失败为 `getResearchRunProgressPercent is not a function`。

## 修复

- 在 `BacktestRunDetail` 新增安全可选的缺数诊断字段，保留 FastAPI 响应序列化所需契约。
- 防守策略分别维护完整的 `target_portfolios` 和执行用 `rebalance_targets`：前者继续记录缺口日的现金/上一目标以供审计；后者仅保留有效快照日期，避免缺口日触发调仓。
- 新增前端缺口展示格式化工具：中文映射 `no_eligible_candidates`、`snapshot_missing`，展示快照/股票池排除统计，未知原因统一降级为中文提示。
- 将数据不可用日期纳入进度计数，新增 `unavailable`，并由 `getResearchRunProgressPercent` 统一计算已处理比例；详情页同步显示“数据不可用”计数。

## 验证命令与实际输出

### 已通过

```powershell
python -m pytest --import-mode=importlib tests/models/test_quant_research_models.py::test_回测详情序列化保留缺数诊断字段 -q
```

结果：`1 passed`。

```powershell
python -m pytest --import-mode=importlib tests/services/test_quant_research_backtest_run_service.py::test_v3_backtest_does_not_execute_fills_on_missing_snapshot_signal_date tests/services/test_quant_research_backtest_run_service.py::test_v3_backtest_result_includes_missing_snapshot_diagnostics -q
```

结果：`2 passed`。

```powershell
frontend\node_modules\.bin\vitest.cmd run src/utils/__tests__/quantResearchProgress.test.ts src/utils/__tests__/dataGapDisplay.test.ts
```

结果（第一次 GREEN）：`2 passed`、`11 passed`。

```powershell
frontend\node_modules\.bin\vitest.cmd run
frontend\node_modules\.bin\vue-tsc.cmd --noEmit
```

结果：Vitest `16 passed`、`65 passed`；随后 `vue-tsc --noEmit` 退出码为 `0`。

```powershell
git diff --check
```

结果：退出码 `0`。

### 已运行但未取得最终输出

```powershell
frontend\node_modules\.bin\vitest.cmd run src/utils/__tests__/quantResearchProgress.test.ts src/utils/__tests__/dataGapDisplay.test.ts
frontend\node_modules\.bin\vue-tsc.cmd --noEmit
```

补充进度百分比工具后的该命令已启动；用户要求停止等待并中断当前轮次前未返回最终输出，因此不将其标记为通过。

### 环境阻断

```powershell
python -m pytest --import-mode=importlib tests/models/test_quant_research_models.py tests/services/test_quant_research_backtest_run_service.py tests/services/test_quant_research_backtest.py tests/routers/test_quant_research.py -q
```

结果：路由测试收集阶段因本地 Python 环境缺少 `pandas` 失败，错误为 `ModuleNotFoundError: No module named 'pandas'`。排除路由文件后运行同组模型和服务测试，结果为 `110 passed, 1 failed`；唯一失败用例同样在导入路由时触发相同的 `pandas` 缺失，非本次修改造成。
## 收尾验证（2026-08-13）

### 变更核对

- `BacktestRunDetail` 已包含六个缺数诊断字段：`data_gaps`、`effective_signal_dates`、`signal_date_count`、`effective_signal_count`、`data_coverage`、`warmup_days`。
- 防守策略使用完整 `target_portfolios` 保存审计目标，并仅将排除 `data_gaps` 日期后的 `rebalance_targets` 传给 `BacktestService`。
- 研究详情已显示中文缺数原因、快照排除统计和股票池排除统计。
- 研究进度已计入 `data_unavailable_signal_dates`，`unavailable`、`pending` 和百分比计算均有覆盖测试。
- 对应 Python 模型/服务测试及前端工具测试均已在工作树中。

### 定向测试结果

```powershell
python -m pytest tests/models/test_quant_research_models.py tests/models/test_quant_research_backtest_models.py tests/services/test_quant_research_backtest_run_service.py -q
```

结果：`53 passed, 1 failed`。唯一失败为路由导入链缺少本地依赖 `pandas`（`ModuleNotFoundError`），发生在既有 `test_create_backtest_returns_conflict_when_lock_is_held`，与本次变更无关；本次涉及的模型、服务和防守回测测试均通过。

```powershell
npm test -- --run src/utils/__tests__/dataGapDisplay.test.ts src/utils/__tests__/quantResearchProgress.test.ts
```

结果：`2 passed` 测试文件，`12 passed` 用例。

```powershell
git diff --check
```

结果：退出码 `0`。

未运行全量整库测试，也未修改 Docker 配置。
