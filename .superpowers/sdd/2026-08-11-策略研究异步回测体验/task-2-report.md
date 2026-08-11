# 任务 2 报告：异步执行回测并写回状态

## 完成内容

- 新增 `BacktestRunService.execute(backtest_id)`：读取排队任务，持有研究运行级 Redis 锁，写入运行中、计算中、成功或失败状态，并在 `finally` 释放锁。
- 成功时持久化 `metrics`、净值曲线、成交、拒单、现金、持仓、行情版本、警告及执行规则等结果字段；失败时记录完整异常日志并写入可读的 `error_summary`。
- `POST /api/quant-research/backtests` 现在创建 queued 文档、启动进程内 asyncio 后台任务并立即返回。
- 新增按研究运行查询任务的 `GET /api/quant-research/research-runs/{run_id}/backtests`；已有详情接口继续按任务 ID 返回结果。
- 重复活动任务或执行锁冲突均返回 409，响应 detail 包含 `research_run_id`，可用于前端恢复轮询。

## RED 证据

首次新增测试后执行：

`.\\.venv\\Scripts\\python.exe -m pytest tests/services/test_quant_research_backtest_run_service.py -k "execute_marks" -q`

`.\\.venv\\Scripts\\python.exe -m pytest tests/routers/test_quant_research.py -k "queued_task" -q`

- 服务测试 2 项失败：`AttributeError: 'BacktestRunService' object has no attribute 'execute'`。
- 路由测试失败：`AttributeError: module 'app.routers.quant_research' has no attribute '_backtest_jobs'`。

自检中补充任务 ID 不变性测试后，再次得到预期失败：成功结果内的历史 `backtest_id` 覆盖了 queued 任务 ID（`legacy-result-id != backtest-1`）。随后限制成功写回字段，仅保存回测结果字段。

## GREEN 证据

新增测试在实现后通过：服务 `2 passed`，路由 `1 passed`。

最终验证：

`.\\.venv\\Scripts\\python.exe -m pytest tests/services/test_quant_research_backtest_run_service.py -q`

`.\\.venv\\Scripts\\python.exe -m pytest tests/routers/test_quant_research.py -q`

`git diff --check`

- 服务测试：11 passed（3 条既有弃用警告）。
- 路由测试：10 passed（3 条既有弃用警告）。
- `git diff --check`：通过。

## 修改文件

- `app/services/quant_research/backtest_run_service.py`
- `app/routers/quant_research.py`
- `tests/services/test_quant_research_backtest_run_service.py`
- `tests/routers/test_quant_research.py`

## 自检

- 未修改 `BacktestService`。
- 后台任务结束后会从 `_backtest_jobs` 移除。
- Redis 锁只在成功获得后释放；回测业务异常不会静默吞掉。
- 任务 ID 与研究运行 ID 不会被计算结果覆盖。

## 风险

- 使用进程内 `asyncio.create_task`：应用进程重启会中断运行中的任务，任务状态可能停留在 `running`，需后续增加启动恢复或超时回收策略。
- 未运行真实 MongoDB/Redis 集成测试；MongoDB 既有活动任务重复数据仍可能导致任务 1 的唯一部分索引部署失败。

## 提交

`12055c4e599272883241e623940a89eee2d33dbb`（随后修订为包含本报告的同一提交）。
