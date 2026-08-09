# 点时因子研究、批量回测与进度可观测性设计

## 目标

将当前“请求到达时临时生成候选股”的模式改为离线批量研究。研究任务在给定历史区间内，按周或月遍历全部调仓日，构建可复现的点时因子快照，并基于快照运行回测。

系统必须同时满足：

- 信号日仅使用当日收盘后可见的数据；
- 信号在下一实际交易日开盘成交；
- 页面能持续显示任务阶段、当前日期、进度、错误和可恢复状态；
- 已完成日期不因服务重启、页面关闭或单日失败而重复计算；
- 候选股页面读取已物化快照，不在 HTTP 请求中执行全市场计算。

## 当前问题

当前接口在每次候选预览时读取全量证券基础信息、信号日前 180 个自然日的全市场日线和全部财务记录，再在 Python 内存中组装并打分。它不适用于批量研究，且存在以下风险：

- 同一日期和策略被重复计算；
- 研究日线未显式限定研究数据源，可能混入多来源数据；
- 当前证券主数据和当前 ST 名称不能完整表达历史时点股票池，存在幸存者偏差和历史状态偏差；
- 研究、快照和回测没有版本化关联；
- 页面只显示一次请求的结果，无法展示历史批处理进度或恢复运行。

## 研究口径

### 调仓与成交

- **信号日**：选定的周度或月度调仓交易日；在该日收盘后计算因子和排名。
- **成交日**：信号日后的下一个 A 股实际交易日；第一版用该日开盘价模拟成交。
- **持仓区间**：成交日起持有至下一次调仓的成交日前。
- **不可成交处理**：第一版记录停牌、涨跌停或无开盘价导致的未成交；不得以不存在的价格强行成交。

### 点时数据

- 日线、PE 和 PB 固定使用一个已声明的研究数据源。
- 20/60 日动量由截至信号日的 `qfq_close` 计算。
- 财务指标通过公告日不晚于信号日的最近可用记录取得。
- 股票池必须按信号日维护上市、退市、ST、停牌和板块状态；当前主数据仅可作为过渡方案，不可被视为严格历史股票池。
- 每次研究固定记录数据版本；原始数据修订后不能静默改写既有研究结果。

## 架构

```text
已校验的研究原始数据（MongoDB）
        │
        ▼
研究运行任务：日期规划、提取、因子计算、写入检查点
        │
        ├── 因子快照表：每个策略、日期、股票的因子与排名
        │
        └── 回测结果表：组合净值、交易、IC 与统计指标
                 │
                 ▼
策略研究页面：运行进度、快照查看、回测报告
```

原始数据继续保存在 MongoDB。批量计算读取指定区间的必要字段并采用向量化处理；第一版可以在任务进程中使用 Polars 或 DuckDB，计算结果写回 MongoDB 供页面查询。这样无需在第一版引入独立数据仓库。

## 数据模型

### 研究运行 `research_runs`

一条记录代表一次可复现的批量研究请求。

```text
run_id
strategy_version
data_version
research_source
start_signal_date / end_signal_date / rebalance_frequency
status: queued | running | partial_success | succeeded | failed | cancelled
stage: planning | loading_data | calculating_factors | writing_snapshots | backtesting | summarizing
total_signal_dates / completed_dates / succeeded_dates / failed_dates / skipped_dates
current_signal_date
started_at / updated_at / heartbeat_at / finished_at
estimated_remaining_seconds
failure_summary
```

每完成一个信号日，任务保存一次检查点。若中断，后续恢复任务只重跑未完成或明确失败的日期。

### 因子快照 `research_factor_snapshots`

唯一键：`strategy_version + data_version + signal_date + symbol`。

```text
strategy_version / data_version / signal_date / symbol
name / universe_eligible / exclusion_reason
roe / operating_cashflow_to_net_income / pe / pb / return_20d / return_60d
各因子百分位分数 / quality_score / value_score / momentum_score
composite_score / rank
signal_trade_date / planned_execution_date
created_at
```

快照覆盖月度五年约 30 万条、周度五年约 130 万条，适合物化保存和按日期读取。

### 回测结果

`research_backtest_runs` 保存运行级汇总；`research_backtest_positions` 和 `research_backtest_trades` 保存每期持仓和交易。它们均关联 `run_id` 和 `data_version`。

第一版汇总至少包含：累计收益、年化收益、最大回撤、波动率、换手率、交易成本、Rank IC、分层收益和失败成交数。

## 批量任务流程

1. 校验原始研究数据覆盖范围、研究数据源和数据版本。
2. 根据频率生成实际 A 股调仓日与对应成交日。
3. 对每个未完成信号日：
   - 读取截至该日的点时股票池、日线与财务数据；
   - 计算质量、估值和动量因子及横截面排名；
   - 写入该日因子快照和排除统计；
   - 原子更新研究运行检查点。
4. 全部快照完成后，按下一交易日开盘价生成交易和组合持仓。
5. 写入回测指标与运行最终状态。

若某一日期数据缺失，记录具体日期和原因；任务可标记为部分成功，已完成快照仍可查看。对于数据修复后的重跑，使用新数据版本或显式强制重建，不覆盖旧版本。

## 页面设计

策略研究页面改为研究结果控制台，包含：

1. **策略定义**：策略版本、因子、频率、持仓数与成交口径。
2. **原始数据状态**：研究源、覆盖区间、最后校验日和数据版本；保留跳转至研究数据同步调度页。
3. **当前研究运行**：阶段、当前信号日、已完成/总日期、成功/失败/跳过数量、速度、预计剩余时间、最近心跳、错误摘要，以及取消和恢复入口。
4. **历史研究运行**：区间、频率、策略/数据版本、状态、完成时间；可打开快照或回测报告。
5. **候选股快照**：日期选择器只显示已完成快照日期；按钮改为“查看候选股快照”，只读查询，不触发重算。
6. **回测结果**：第一版展示运行级摘要；详细净值、交易、IC 和分层图表可作为下一阶段页面或标签页。

任务进度由后端持久化，前端通过轮询运行详情显示；刷新页面后根据未完成运行恢复显示。客户端不依据本地计时器推测进度。

## API 边界

```text
GET  /quant-research/data-status
GET  /quant-research/snapshot-status?strategy_version=...
POST /quant-research/research-runs
GET  /quant-research/research-runs
GET  /quant-research/research-runs/{run_id}
POST /quant-research/research-runs/{run_id}/resume
POST /quant-research/research-runs/{run_id}/cancel
GET  /quant-research/snapshot-dates?strategy_version=...&data_version=...
GET  /quant-research/snapshots?strategy_version=...&data_version=...&signal_date=...
GET  /quant-research/backtests/{run_id}
```

旧 `candidate-preview` 不再计算候选股票；实施时将其迁移为快照读取接口或删除，避免接口名称与行为不一致。

## 可观测性与失败恢复

- 每个信号日完成后更新 `heartbeat_at` 和检查点。
- 页面显示当前阶段、当前日期、明确计数和预计剩余时间；只显示百分比不足以定位卡点。
- 若心跳超时，状态显示“可能中断”，允许恢复而不自动重复运行。
- 失败记录包含阶段、信号日、错误摘要和是否可重试。
- 同参数且同数据版本的成功运行默认复用；只有显式强制重建才重复计算。

## 测试与验收

- 调仓日与成交日：周末、节假日和月末均映射到正确的实际交易日。
- 点时性：公告日晚于信号日的财务数据不得参与计算；成交价格不得使用信号日后才出现的数据。
- 幂等性：重复运行不产生重复快照或交易。
- 恢复：在任一信号日中断后可从检查点继续。
- 一致性：固定策略、数据版本和区间重复运行得到相同快照与回测结果。
- 页面：刷新后恢复进度；未构建日期不可作为快照查询；失败日期和原因可见。
- 性能：候选快照查询不执行全市场因子计算；批量运行的进度至少每完成一个信号日更新一次。

## 分阶段交付

1. 固定研究数据源、数据版本和点时股票池口径，建立研究运行与快照模型。
2. 完成按月批量构建快照、检查点、恢复和页面进度面板。
3. 实现下一交易日开盘成交的基础回测与运行级指标。
4. 增加周度频率、IC/分层分析、交易约束和历史股票池完善。
