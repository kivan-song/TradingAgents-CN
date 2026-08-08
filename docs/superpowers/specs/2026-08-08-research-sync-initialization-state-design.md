# 研究数据同步初始化状态机

## 目标

研究日线同步必须在首次五年全量数据经过完整校验后，才切换至日常增量；并且不能因预取复权因子而触发 Tushare `adj_factor` 限流。

## 状态

`research_market_data_sync_state` 新增并持久化：

- `initialized`：仅在完整初始化成功后为 `true`。
- `initialization_start_date`、`initialization_target_date`：首次初始化的固定范围。
- `initialization_next_end_date`：下一次需要继续处理的最晚交易日。

初始化期间这些字段允许持久化，但绝不更新 `last_successful_trade_date` 为增量水位。

## 数据流

1. 无初始化状态时，以目标交易日向前五年确定固定范围。
2. 交易日按最新到最早处理；首个交易日的批量 `daily` 和 `adj_factor` 响应提供全量前复权基准，不额外调用 `adj_factor`。
3. 每日完成日线、PE/PB 和校验后，更新 `initialization_next_end_date`。
4. 全部日期成功后，原子写入 `initialized=true`、`last_successful_trade_date=initialization_target_date`，并清除初始化断点字段。
5. 已初始化后，仅用交易日历从最后成功日到目标日补齐并复核最近成功日。

## 失败处理与验收

- 任何日的请求、写入或校验失败都不得切换到增量状态。
- 下次执行从持久化断点继续，不重复请求已完成区间。
- 首次初始化不发起单独的复权因子预取；每个处理日期仅使用批量日线和批量复权因子请求。
- 测试覆盖：倒序初始化、失败后的断点续跑、初始化完成后增量切换、没有额外预取请求。
