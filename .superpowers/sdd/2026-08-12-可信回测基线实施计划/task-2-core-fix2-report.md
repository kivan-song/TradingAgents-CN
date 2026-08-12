# 任务二账本复审 P1 修复报告

## 状态

已完成。

## 根因

卖出时，`corporate_action_adjustment` 使用了 `raw_sell_notional - fill["cost"]`。由于该调整会被加入净值，卖出手续费和印花税被错误地作为公司行动调整加回，抵消了交易成本。

## 修复

公司行动调整现在只计算：

```text
released_measurement_value - raw_sell_notional
```

卖出手续费和印花税继续通过现金扣减，并保留在 `transaction_cost` 中，不再进入公司行动调整。

## TDD 验证

新增回归用例覆盖买入佣金、卖出佣金和印花税，并验证计入费用后的最终净值相较无费用场景准确少 10 元卖出成本，同时公司行动调整保持为 0。

## 测试

- 聚焦回归：`4 passed, 11 deselected`
- 回测服务单测：`15 passed`
- `git diff --check`：通过
- 测试输出包含 2 条既有 Pydantic 弃用警告，不影响本次测试结果。
