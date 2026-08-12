# 任务一 P1 修复报告

## 状态

已完成限定复审发现的唯一新增 P1 修复，未扩展任务范围。

## 修复内容

- 新增存量研究定义的受控校验。
- 当前引擎仅允许 `raw_open_close_v1` / `unadjusted_raw_price`。
- 字段齐全但声明 `total_return_v2` / `qfq_total_return_chain_v1` 的定义，在创建回测任务前被拒绝。
- 直接执行存量研究运行时复用同一校验，避免绕过创建任务入口。
- 使用稳定错误码 `research_run_rebuild_required`，并明确返回不支持的字段和值及重建提示。

## TDD 证据

- RED：新增回归测试后，在未修复代码上失败，原因为总收益定义未被拒绝。
- GREEN：完成最小校验后，新增回归测试通过。

## 测试摘要

- 聚焦回归测试：`3 passed, 20 deselected`。
- 服务测试文件：`22 passed, 1 failed`。
- 失败项为既有路由测试导入 `pandas` 时的本机依赖缺失：`ModuleNotFoundError: No module named 'pandas'`，与本次改动无关。
- `git diff --check`：通过。
