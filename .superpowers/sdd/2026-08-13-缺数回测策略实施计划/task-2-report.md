# 任务 2 实施报告

## 修改文件

- `app/services/quant_research/backtest_run_service.py`
- `tests/services/test_quant_research_backtest_run_service.py`

## 设计决策

- 防守型策略的 `_load_defensive_targets` 现在返回 `targets`、`rule_summary` 和 `data_gaps` 三元组，并接收研究运行中的 `data_unavailable_signal_dates`。
- 计划日期缺少快照时不读取或伪造因子数据：在首个有效组合前生成空目标表示持有现金；已有有效组合后复制该组合，不更新 `current_codes`，因而不会产生额外换仓。
- 缺口诊断优先保留研究运行中对应日期的原因及排除统计；没有记录时使用 `snapshot_missing` 和空统计。
- 防守型回测结果增加缺口列表、有效信号日期、计划/有效信号计数、覆盖率和预热天数；`execute()` 的结果字段白名单同步持久化这些字段。传统策略和回测引擎的成本、成交、行情、风险参数均未修改。
- 测试先新增并运行失败用例，再实施最小改动；覆盖首段现金、后续沿用组合、结果统计及异步任务持久化，并保留既有有效快照换仓测试。

## 测试命令及实际输出摘要

### 本地失败验证

```powershell
python -m pytest --import-mode=importlib tests/services/test_quant_research_backtest_run_service.py -q
```

新增用例在实现前按预期失败：加载器不接受第三个缺口参数，首个空快照抛出 `defensive_snapshot_missing`，`execute()` 未写入 `data_gaps`。同次运行另有既有路由测试因本机缺少 `pandas` 导入失败。

### Docker 定向验证

```powershell
$taskRoot = (Get-Location).Path
docker compose -p tradingagents-feature --env-file 'D:\songqiwang\trading\TradingAgents-CN\.env' -f docker-compose.hub.nginx.yml -f 'D:\songqiwang\trading\TradingAgents-CN-fork\docker-compose.local.yml' run --rm --no-deps -v "${taskRoot}:/app" backend sh -lc "pip install --quiet pytest==8.4.2 pytest-asyncio==1.2.0 && python -m pytest --import-mode=importlib tests/services/test_quant_research_backtest_run_service.py tests/services/test_quant_research_backtest.py -q"
```

实际结果：`96 passed, 3 warnings in 10.50s`。警告为既有 Pydantic 弃用提示、配置管理弃用提示，以及 Docker Compose 的未设置密钥/`version` 字段提示；不影响测试通过。

## 审查修复轮次

### 修改内容

- `_load_defensive_targets` 先将计划日期解析、升序排列并校验唯一性；缺口时使用显式 `previous_target` 复制上一有效目标，首个缺口保持空目标，不再依赖字典最大键。
- `_run_unlocked` 复用相同的日期排序和重复校验来计算有效日期、计划信号数与预热天数，避免输入存储顺序造成统计偏差。
- 若存在重复日期，加载和结果构造路径均抛出 `ValueError("duplicate_signal_date:<date>")`。
- 新增乱序计划和重复日期回归测试；有效且不重复的既有路径保持不变。

### 失败验证与定向测试

实现前执行新增用例，出现三项预期失败：乱序时 2021-11-19 被错误设置为空目标、缺口诊断顺序错误、重复日期未抛错。

Docker 定向测试命令同上，修复后实际结果：`97 passed, 3 warnings in 7.07s`。警告仍为既有 Pydantic/配置弃用提示及 Docker Compose 环境提示。
