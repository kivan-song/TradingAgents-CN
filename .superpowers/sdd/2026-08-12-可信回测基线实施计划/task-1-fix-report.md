# 任务 1 P1 修复报告：可信回测基线

## 状态

已完成三项用户裁决的修复并通过聚焦测试。

## 红绿测试记录

### 红灯

先新增或调整以下测试：

- 新研究实验定义必须与现有原始开收盘回测口径一致。
- 缺少 `initial_cash` 或 `corporate_action_mode` 的存量研究运行必须在创建回测任务前受控拒绝。
- 三项回测比较时，第三项的 `top_n`、`initial_cash` 或 `corporate_action_mode` 不一致必须被拒绝。

命令：

```powershell
pytest tests/services/test_research_run_service.py tests/services/test_quant_research_backtest_run_service.py -q -k "persists_portfolio_parameters or rejects_legacy_definition or rejects_non_comparable_third_backtest"
```

输出：`5 failed, 28 deselected`。失败原因分别为实验定义仍标记 `total_return_v2`、旧定义未拒绝、第三项比较未校验。

### 绿灯

最小实现后运行同一命令：

```powershell
pytest tests/services/test_research_run_service.py tests/services/test_quant_research_backtest_run_service.py -q -k "persists_portfolio_parameters or rejects_legacy_definition or rejects_non_comparable_third_backtest"
```

输出：`5 passed, 28 deselected, 2 warnings`。

最终聚焦验证：

```powershell
pytest tests/models/test_quant_research_models.py tests/services/test_research_run_service.py tests/services/test_quant_research_backtest_run_service.py tests/services/test_quant_research_experiment_service.py -q -k "not create_backtest_returns_conflict_when_lock_is_held"
git diff --check
```

输出：`47 passed, 1 deselected, 2 warnings`；`git diff --check` 无输出且退出码为 0。

## 变更

1. 新研究运行实验定义统一使用 `execution_rules_version="raw_open_close_v1"` 与 `corporate_action_mode="unadjusted_raw_price"`，与当前实际回测结果一致。
2. 创建回测任务前校验旧研究定义。缺少 `initial_cash` 或 `corporate_action_mode` 时，抛出稳定错误码 `research_run_rebuild_required`，并提示“请重建研究运行后再创建回测”；不会触发 `KeyError` 或静默使用新口径。
3. 多回测比较改为将每一个后续对象与首项执行 `ExperimentService.assert_comparable`，使第三项不能绕过完整可比字段校验。

## Docker 部署与验证

按项目 Docker 启动指南，仅重建受影响的后端服务：

```powershell
docker compose up -d --build backend
docker compose ps backend
Invoke-WebRequest -UseBasicParsing http://localhost:8000/api/health
```

输出：后端容器状态 `healthy`，健康接口返回 `200`。Compose 仅提示既有 `version` 字段弃用，以及复用现有网络和卷的警告，未阻断部署。

## 提交

待本报告随本次修复一并提交。

## 环境限制与关注点

- 聚焦测试通过，但包含两个既有 Pydantic v2 配置弃用警告。
- 未运行前端测试；本次严格限定为三项后端 P1 修复，未触及前端。
