# 研究数据定时同步 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (\`- [ ]\`) syntax for tracking.

**Goal:** 将研究所需日线、复权因子和 PE/PB 统一为调度中心可观察、可控制的单一任务，首次初始化近 5 年，此后交易日 18:00 增量同步。

**Architecture:** 新的研究同步服务负责交易日判断、初始化/增量边界、日线/因子/估值顺序和校验；一个 APScheduler 包装任务负责互斥及实时执行记录。研究页只读取状态并链接至调度中心。

**Tech Stack:** FastAPI、APScheduler、Motor/MongoDB、Tushare Pro、Vue 3、Element Plus、pytest、Vitest。

## Global Constraints

- 任务 ID 为 \`research_market_data_sync\`；时区 \`Asia/Shanghai\`；cron 为工作日 18:00。
- 非 A 股交易日不得调用数据源；初始化为最近交易日向前 5 年；增量复核最近成功日并补齐后续交易日。
- 每条研究日线保存原始 OHLC、\`adj_factor\`、前复权 OHLC、PE/PB 与校验状态；唯一键保持 \`symbol + trade_date + data_source + period\`。
- 动量使用 \`qfq_close\`；未来回测成交必须使用原始价。
- 执行历史实时显示阶段、当前项、完成数、总数及百分比；研究页不再有同步按钮或专属任务记录。

---

## File Structure

- Create: \`app/services/quant_research/research_market_data_sync_service.py\` — 同步编排、水位与校验。
- Create: \`app/worker/research_market_data_sync.py\` — 调度包装、互斥和进度上报。
- Create: \`tests/services/test_research_market_data_sync.py\`、\`tests/worker/test_research_market_data_sync.py\`。
- Modify: \`tradingagents/dataflows/providers/china/tushare.py\`、\`app/services/historical_data_service.py\` — 原始价、因子及幂等写入。
- Modify: \`app/services/scheduler_service.py\`、\`app/routers/scheduler.py\`、\`app/main.py\`、\`app/core/config.py\`、\`.env.example\`。
- Modify: \`app/services/quant_research/data_snapshot_service.py\`、\`app/routers/quant_research.py\`、\`app/models/quant_research.py\`。
- Modify: \`frontend/src/views/QuantResearch/index.vue\`、\`frontend/src/api/quantResearch.ts\`、\`frontend/src/views/System/SchedulerManagement.vue\`、\`frontend/src/api/scheduler.ts\`。
- Modify/create relevant pytest and Vitest files.

### Task 1: 让调度执行记录可实时原位更新

**Files:**
- Modify: \`app/services/scheduler_service.py:150-220,760-850,1065-1160\`
- Modify: \`app/routers/scheduler.py:140-185\`
- Test: \`tests/services/test_scheduler_execution_progress.py\`

**Interfaces:**
- Produces: \`create_execution(job_id: str, *, is_manual: bool) -> str\`、\`update_execution(execution_id: str, *, stage: str, progress: int, current_item: str | None, processed_items: int, total_items: int, message: str | None) -> None\`、\`finish_execution(execution_id: str, *, status: str, summary: dict) -> None\`.
- Consumes: 调度包装任务的执行 ID；前端仍经 \`GET /api/scheduler/executions\` 查询。

- [ ] **Step 1: 写入失败测试**

\`\`\`python
@pytest.mark.asyncio
async def test_progress_updates_the_same_running_record(service, executions):
    execution_id = await service.create_execution("research_market_data_sync", is_manual=False)
    await service.update_execution(
        execution_id, stage="估值", progress=60, current_item="2026-08-03",
        processed_items=3, total_items=5, message="正在回填 PE/PB",
    )
    record = await executions.find_one({"_id": ObjectId(execution_id)})
    assert (record["status"], record["stage"], record["progress"]) == ("running", "估值", 60)
    assert (record["processed_items"], record["total_items"]) == (3, 5)
\`\`\`

- [ ] **Step 2: 运行并确认失败**

Run: \`pytest tests/services/test_scheduler_execution_progress.py::test_progress_updates_the_same_running_record -v\`

Expected: FAIL，缺少执行记录接口。

- [ ] **Step 3: 实现最小接口和去重事件处理**

\`\`\`python
await db.scheduler_executions.update_one(
    {"_id": ObjectId(execution_id), "status": "running"},
    {"$set": {**fields, "updated_at": get_utc8_now()}},
)
\`\`\`

创建记录时写入 \`status='running'\` 和 \`progress=0\`；完成时只转换同一条记录。APScheduler 事件监听器对 \`research_market_data_sync\` 不再自动新建成功/失败记录，避免与包装任务记录重复。手动触发须把新创建的执行 ID 只传给该次运行，不能污染后续 cron 参数。

- [ ] **Step 4: 添加终态/去重测试并运行**

Run: \`pytest tests/services/test_scheduler_execution_progress.py -v\`

Expected: PASS。

- [ ] **Step 5: 提交**

\`\`\`bash
git add app/services/scheduler_service.py app/routers/scheduler.py tests/services/test_scheduler_execution_progress.py
git commit -m "feat: support live scheduler execution progress"
\`\`\`

### Task 2: 拉取和保存原始日线、复权因子及前复权价

**Files:**
- Modify: \`tradingagents/dataflows/providers/china/tushare.py:552-640\`
- Modify: \`app/services/historical_data_service.py:35-70,110-190,260-330\`
- Test: \`tests/services/test_research_market_data_sync.py\`

**Interfaces:**
- Produces: \`TushareProvider.get_research_daily_data(symbol, start_date, end_date) -> DataFrame\`，列为 \`raw_open/raw_high/raw_low/raw_close/volume/amount/adj_factor/trade_date\`；\`HistoricalDataService.save_research_daily_data(symbol, dataframe) -> int\`。

- [ ] **Step 1: 写入失败测试**

\`\`\`python
def test_research_document_preserves_raw_and_derived_qfq(service):
    doc = service.build_research_daily_document("000001", {
        "trade_date": "2026-08-03", "open": 10, "high": 12,
        "low": 9, "close": 11, "adj_factor": 2,
    }, latest_adj_factor=4)
    assert (doc["raw_close"], doc["adj_factor"], doc["qfq_close"]) == (11.0, 2.0, 5.5)
    assert doc["open"] == doc["raw_open"]
\`\`\`

- [ ] **Step 2: 运行并确认失败**

Run: \`pytest tests/services/test_research_market_data_sync.py::test_research_document_preserves_raw_and_derived_qfq -v\`

Expected: FAIL，构建函数不存在。

- [ ] **Step 3: 最小实现**

\`\`\`python
raw = await asyncio.to_thread(self.api.daily, ts_code=ts_code, start_date=start, end_date=end)
factors = await asyncio.to_thread(self.api.adj_factor, ts_code=ts_code, start_date=start, end_date=end)
merged = raw.merge(factors[["trade_date", "adj_factor"]], on="trade_date", how="inner")
qfq_close = raw_close * adj_factor / latest_adj_factor
\`\`\`

保存 \`raw_*\`、\`qfq_*\`、\`adj_factor\`、兼容的原始 \`open/high/low/close\` 和初始 \`validation\`；使用现有唯一索引与 upsert，不改变其他数据源普通同步的语义。

- [ ] **Step 4: 加入缺因子及重复写入测试并运行**

Run: \`pytest tests/services/test_research_market_data_sync.py -v\`

Expected: PASS。

- [ ] **Step 5: 提交**

\`\`\`bash
git add tradingagents/dataflows/providers/china/tushare.py app/services/historical_data_service.py tests/services/test_research_market_data_sync.py
git commit -m "feat: persist raw and adjusted research daily data"
\`\`\`

### Task 3: 编排初始化、增量、水位和校验

**Files:**
- Create: \`app/services/quant_research/research_market_data_sync_service.py\`
- Test: \`tests/services/test_research_market_data_sync.py\`

**Interfaces:**
- Produces: \`ResearchMarketDataSyncService.run(progress_callback, *, force: bool = False) -> dict\`、\`get_status() -> dict\`。
- Uses: \`research_market_data_sync_state\`，字段 \`initialized\`、\`last_successful_trade_date\`、\`last_validation_at\`、\`failure_summary\`。

- [ ] **Step 1: 写入失败测试**

\`\`\`python
@pytest.mark.asyncio
async def test_incremental_run_rechecks_last_success_day(service):
    await service.set_state({"initialized": True, "last_successful_trade_date": "2026-08-01"})
    assert await service.pending_days() == ["2026-08-01", "2026-08-04"]

@pytest.mark.asyncio
async def test_validation_failure_does_not_advance_watermark(service):
    service.validate_trade_date = AsyncMock(return_value={"valid": False, "errors": ["missing adj_factor"]})
    with pytest.raises(ResearchDataValidationError):
        await service.run(noop_progress)
    assert (await service.get_state())["last_successful_trade_date"] is None
\`\`\`

- [ ] **Step 2: 运行并确认失败**

Run: \`pytest tests/services/test_research_market_data_sync.py::test_incremental_run_rechecks_last_success_day tests/services/test_research_market_data_sync.py::test_validation_failure_does_not_advance_watermark -v\`

Expected: FAIL，服务不存在。

- [ ] **Step 3: 实现按日顺序及校验**

\`\`\`python
for trade_date in pending_days:
    await report("日线与复权", done, total, trade_date)
    await self.sync_quotes_and_factors(trade_date)
    await report("估值", done, total, trade_date)
    await self.sync_valuations(trade_date)
    validation = await self.validate_trade_date(trade_date)
    if not validation["valid"]:
        raise ResearchDataValidationError(trade_date, validation["errors"])
    await self.advance_watermark(trade_date)
\`\`\`

交易日必须来自 Tushare 交易日历而非仅靠工作日。校验：唯一性、原始 OHLC/因子完整且为有限正数、high/low 边界、前复权重算一致性、PE/PB 缺失统计。停牌或非正 PE/PB 标记为因子不适用，而非填造数值。

- [ ] **Step 4: 加入非交易日、估值顺序和状态测试并运行**

Run: \`pytest tests/services/test_research_market_data_sync.py -v\`

Expected: PASS。

- [ ] **Step 5: 提交**

\`\`\`bash
git add app/services/quant_research/research_market_data_sync_service.py tests/services/test_research_market_data_sync.py
git commit -m "feat: add validated research market data sync"
\`\`\`

### Task 4: 注册调度包装并实时上报进度

**Files:**
- Create: \`app/worker/research_market_data_sync.py\`
- Modify: \`app/main.py:270-576\`、\`app/core/config.py\`、\`.env.example\`
- Test: \`tests/worker/test_research_market_data_sync.py\`

**Interfaces:**
- Produces: \`run_research_market_data_sync(execution_id: str | None = None, is_manual: bool = False) -> dict\`。

- [ ] **Step 1: 写入失败测试**

\`\`\`python
@pytest.mark.asyncio
async def test_job_marks_skipped_on_non_trading_day(job, scheduler):
    job.sync_service.is_trading_day = AsyncMock(return_value=False)
    result = await job.run()
    assert result["status"] == "skipped"
    scheduler.finish_execution.assert_awaited_once()
\`\`\`

- [ ] **Step 2: 运行并确认失败**

Run: \`pytest tests/worker/test_research_market_data_sync.py::test_job_marks_skipped_on_non_trading_day -v\`

Expected: FAIL，包装任务不存在。

- [ ] **Step 3: 实现包装和注册**

\`\`\`python
async with research_sync_lock:
    execution_id = execution_id or await scheduler.create_execution(JOB_ID, is_manual=is_manual)
    await service.run(lambda stage, done, total, item: scheduler.update_execution(
        execution_id, stage=stage, progress=round(done * 100 / max(total, 1)),
        processed_items=done, total_items=total, current_item=item, message=stage,
    ))
\`\`\`

锁被占用时将记录完成为 \`skipped\`，说明“上一轮仍在运行”。添加 \`RESEARCH_MARKET_DATA_SYNC_ENABLED=true\`、\`RESEARCH_MARKET_DATA_SYNC_CRON=\"0 18 * * 1-5\"\`，在 \`main.py\` 注册并按开关暂停。手动触发默认仍执行交易日检查，仅 \`force=true\` 可以跳过。

- [ ] **Step 4: 加入 cron、互斥与异常记录测试并运行**

Run: \`pytest tests/worker/test_research_market_data_sync.py -v\`

Expected: PASS。

- [ ] **Step 5: 提交**

\`\`\`bash
git add app/worker/research_market_data_sync.py app/main.py app/core/config.py .env.example tests/worker/test_research_market_data_sync.py
git commit -m "feat: schedule research market data sync"
\`\`\`

### Task 5: 改用前复权动量并删除研究页手动任务流

**Files:**
- Modify: \`app/services/quant_research/data_snapshot_service.py\`
- Modify: \`app/routers/quant_research.py\`、\`app/models/quant_research.py\`
- Modify: \`tests/services/test_quant_research_snapshot.py\`、\`tests/routers/test_quant_research.py\`、\`tests/routers/test_quant_research_sync_tasks.py\`

**Interfaces:**
- Produces: 数据状态含 \`coverage_start\`、\`coverage_end\`、\`last_successful_trade_date\`、\`validation_status\`、\`scheduler_job_id='research_market_data_sync'\`。

- [ ] **Step 1: 写入失败测试**

\`\`\`python
def test_snapshot_momentum_uses_qfq_close(snapshot_service, basic, financial):
    quotes = quote_history(raw_close_61_days_ago=100, qfq_close_61_days_ago=10,
                           raw_close_today=110, qfq_close_today=20)
    securities, _ = snapshot_service.assemble_snapshot([basic], quotes, [financial], date(2026, 8, 4))
    assert securities[0]["return_60d"] == 100.0
\`\`\`

- [ ] **Step 2: 运行并确认失败**

Run: \`pytest tests/services/test_quant_research_snapshot.py::test_snapshot_momentum_uses_qfq_close -v\`

Expected: FAIL，快照仍读取 \`close\`。

- [ ] **Step 3: 实现快照与 API 收敛**

\`\`\`python
close = self._as_positive_float(latest_quote.get("qfq_close"))
close_20_days_ago = self._as_positive_float(history[-21].get("qfq_close"))
close_60_days_ago = self._as_positive_float(history[-61].get("qfq_close"))
\`\`\`

数据状态从同步水位读取覆盖与校验字段；删除历史日线/估值同步 POST 端点、请求模型和用户研究同步任务流，并将旧测试改为验证状态 API。

- [ ] **Step 4: 运行后端研究测试**

Run: \`pytest tests/services/test_quant_research_snapshot.py tests/services/test_quant_research_data_status.py tests/routers/test_quant_research.py tests/routers/test_quant_research_sync_tasks.py -v\`

Expected: PASS。

- [ ] **Step 5: 提交**

\`\`\`bash
git add app/services/quant_research/data_snapshot_service.py app/routers/quant_research.py app/models/quant_research.py tests/services/test_quant_research_snapshot.py tests/services/test_quant_research_data_status.py tests/routers/test_quant_research.py tests/routers/test_quant_research_sync_tasks.py
git commit -m "feat: use adjusted research prices in snapshots"
\`\`\`

### Task 6: 收敛研究页并显示实时执行进度

**Files:**
- Modify: \`frontend/src/views/QuantResearch/index.vue\`、\`frontend/src/api/quantResearch.ts\`
- Modify: \`frontend/src/views/System/SchedulerManagement.vue\`、\`frontend/src/api/scheduler.ts\`
- Test: \`frontend/src/views/QuantResearch/index.spec.ts\`、\`frontend/src/views/System/SchedulerManagement.spec.ts\`

- [ ] **Step 1: 写入失败组件测试**

\`\`\`ts
it('does not render manual research sync buttons', () => {
  const wrapper = mount(QuantResearch)
  expect(wrapper.text()).not.toContain('同步历史日线')
  expect(wrapper.text()).not.toContain('回填同期 PE/PB')
})
it('renders a running execution stage and progress', async () => {
  mockExecutions([{ status: 'running', stage: '估值', progress: 60,
    processed_items: 3, total_items: 5, current_item: '2026-08-03' }])
  const wrapper = mount(SchedulerManagement)
  await flushPromises()
  expect(wrapper.text()).toContain('估值')
  expect(wrapper.text()).toContain('3 / 5')
})
\`\`\`

- [ ] **Step 2: 运行并确认失败**

Run: \`cd frontend && yarn vitest run src/views/QuantResearch/index.spec.ts src/views/System/SchedulerManagement.spec.ts\`

Expected: FAIL，旧研究控制仍存在且执行记录类型缺少阶段字段。

- [ ] **Step 3: 最小界面实现**

移除日期选择器、两步按钮、SSE/轮询计时器和 \`syncTasks\`；替换为“研究数据维护”只读卡，展示覆盖范围、最近成功交易日、校验状态，并跳转 \`/settings/scheduler\`。调度执行表/详情在运行中展示 \`stage\`、\`ElProgress\`、\`processed_items / total_items\` 和 \`current_item\`；保留现有 5 秒自动刷新，打开历史弹窗后立即刷新。

- [ ] **Step 4: 运行前端测试和构建**

Run: \`cd frontend && yarn vitest run src/views/QuantResearch/index.spec.ts src/views/System/SchedulerManagement.spec.ts && yarn build\`

Expected: PASS，无 TypeScript 或模板错误。

- [ ] **Step 5: 提交**

\`\`\`bash
git add frontend/src/views/QuantResearch/index.vue frontend/src/api/quantResearch.ts frontend/src/views/System/SchedulerManagement.vue frontend/src/api/scheduler.ts frontend/src/views/QuantResearch/index.spec.ts frontend/src/views/System/SchedulerManagement.spec.ts
git commit -m "feat: manage research data sync from scheduler"
\`\`\`

### Task 7: 全链路验证与操作说明

**Files:**
- Modify: 实际存在的量化研究操作说明（\`README.md\` 或 \`docs/\`）
- Test: 前述研究、调度和组件测试

- [ ] **Step 1: 写入首次初始化后增量的集成测试**

\`\`\`python
@pytest.mark.asyncio
async def test_initialize_then_incremental_sync_reports_progress(service):
    events = []
    await service.run(lambda stage, done, total, item: events.append((stage, done, total, item)))
    await service.run(lambda stage, done, total, item: events.append((stage, done, total, item)))
    assert any(stage == "日线与复权" for stage, *_ in events)
    assert any(stage == "校验" for stage, *_ in events)
    assert (await service.get_state())["initialized"] is True
\`\`\`

- [ ] **Step 2: 运行后端全链路测试**

Run: \`pytest tests/services/test_research_market_data_sync.py tests/worker/test_research_market_data_sync.py tests/services/test_quant_research_snapshot.py tests/routers/test_quant_research.py tests/services/test_scheduler_execution_progress.py -v\`

Expected: PASS。

- [ ] **Step 3: 更新操作说明**

说明首次在“系统管理 → 定时任务”点击“立即执行”会初始化近 5 年；平日 18:00 自动补齐；非交易日跳过；进度、失败与重试都在调度中心完成，研究页不再有同步按钮。

- [ ] **Step 4: 运行完整验证**

Run: \`pytest tests/services/test_research_market_data_sync.py tests/worker/test_research_market_data_sync.py tests/services/test_quant_research_snapshot.py tests/routers/test_quant_research.py tests/services/test_scheduler_execution_progress.py -v && cd frontend && yarn build\`

Expected: 全部 PASS，前端构建成功。

- [ ] **Step 5: 提交**

\`\`\`bash
git add README.md docs tests
git commit -m "docs: explain scheduled research data maintenance"
\`\`\`

