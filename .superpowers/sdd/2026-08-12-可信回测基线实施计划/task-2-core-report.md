# 任务二核心子任务报告

状态：已完成。

变更范围仅限 `BacktestService` 与其服务测试：

- 订单成交和手续费继续以原始开盘价及原始成交金额计算。
- 持仓在成交日以原始开盘成交金额建立计量价值；跨日持仓按相邻 `qfq_close` 的比值更新计量价值。
- 持仓缺失或无效 `qfq_close` 时抛出 `ValueError: missing_or_invalid_qfq_close:<code>`。
- 未启用 `total_return_v2` 或修改运行服务、研究服务、前端、指标模块。

TDD：先新增三项最小测试并验证红灯：除权日的原始收盘价跳变不应造成虚假亏损、缺失前复权收盘价报受控错误、手续费仍以原始开盘价成交金额计算；实现后转绿。

验证：

- `pytest tests/services/test_quant_research_backtest.py -q`：`11 passed`（有 2 条既有 Pydantic 弃用警告）。
- `python -m py_compile app/services/quant_research/backtest_service.py`：通过。
- `git diff --check`：通过。
