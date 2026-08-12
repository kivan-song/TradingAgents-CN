# 任务一 P1 修复报告

## 状态

已完成，仅处理任务一现有工作树变更及其测试夹具。

## 修复内容

- 研究实验定义继续使用 `raw_open_close_v1` / `unadjusted_raw_price`，未启用尚未实现的总收益口径。
- 存量研究运行的 `definition` 缺失或不是字典时，在创建回测任务前受控拒绝，并报告缺少 `initial_cash`、`corporate_action_mode`；字典定义缺字段时沿用同一受控拒绝。
- 回测比较逐一校验基准之外的所有回测文档，覆盖三项及以上回测的完整可比性校验。

## TDD 验证

- 先新增“存量研究运行缺少 definition 时受控拒绝”测试，确认红灯：`1 failed`，失败原因为未抛出 `ResearchRunRebuildRequiredError`。
- 补充最小实现及合法定义测试夹具后，聚焦测试通过：`48 passed, 1 deselected`。
- `git diff --check`：通过。

## 范围说明

未实现公司行动总收益账本、周频策略或日频风险引擎；未修改部署配置。
