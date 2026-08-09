# 点时因子快照与批量研究运行实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 支持按历史区间和周/月频率离线构建点时因子快照，并让策略研究页显示持久化进度和历史候选结果。

**Architecture:** MongoDB 保存原始研究数据与版本化结果；APScheduler 执行只携带 `run_id` 的研究任务。每完成一个信号日，服务写入快照和检查点；HTTP 与页面只读取运行和快照，不在线重算。

**Tech Stack:** FastAPI、Motor/MongoDB、APScheduler、Pydantic、Vue 3、TypeScript、Element Plus、pytest。

## 全局约束

- 研究源固定 `tushare`，日线查询必须带 `period="daily"` 和 `data_source="tushare"`。
- 信号日收盘后计算，计划成交日为下一个 A 股交易日开盘。
- 运行与快照必须记录 `strategy_version`、`data_version`、`universe_mode`。
- 历史 ST/退市状态未完整同步；第一版必须标记 `universe_mode="transitional"`，不得宣称严格点时股票池。
- 每个信号日完成后持久化检查点；服务重启后只允许用户恢复，禁止自动重跑。
- 本期不实现撮合、净值、IC 或分层收益。
- 所有用户文案、注释和提交信息使用中文。

## 文件结构

- `app/models/quant_research.py`：运行、阶段、快照请求和响应模型。
- `app/services/quant_research/research_calendar_service.py`：信号日和成交日规划。
- `app/services/quant_research/snapshot_repository.py`：运行、快照、索引和检查点读写。
- `app/services/quant_research/research_run_service.py`：提交、执行、恢复、取消和查询。
- `app/services/quant_research/data_snapshot_service.py`：指定源的点时输入读取。
- `app/services/quant_research/research_service.py`：完整因子评分及排名。
- `app/routers/quant_research.py`：运行与快照 API。
- `app/main.py`：研究任务调度入口与陈旧任务恢复标记。
- `frontend/src/api/quantResearch.ts`、`frontend/src/views/QuantResearch/index.vue`：研究控制台。

### Task 1：定义研究运行与快照模型

**Files:** Modify `app/models/quant_research.py`; Test `tests/models/test_quant_research_models.py`。

**Produces:** `ResearchRunRequest`、`ResearchRunStatus`、`ResearchRunDetail`、`FactorSnapshotResponse`。

- [ ] **Step 1: 写失败测试。**

```python
def test_research_run_request_uses_fixed_strategy_and_source():
    request = ResearchRunRequest(start_date=date(2021, 1, 1), end_date=date(2021, 12, 31))
    assert request.strategy_version == "a_share_quality_value_momentum_v1"
    assert request.research_source == "tushare"
    assert request.force_rebuild is False
```

- [ ] **Step 2: 运行 `pytest tests/models/test_quant_research_models.py::test_research_run_request_uses_fixed_strategy_and_source -v`，确认因模型不存在而失败。**
- [ ] **Step 3: 实现 `ResearchRunRequest`。** 字段为区间、频率、固定策略版本、`Literal["tushare"]` 研究源和强制重建开关；校验开始日期不晚于结束日期。定义状态 `queued/running/partial_success/succeeded/failed/cancelled` 与阶段 `planning/loading_data/calculating_factors/writing_snapshots/summarizing`。
- [ ] **Step 4: 运行 `pytest tests/models/test_quant_research_models.py -v`，确认通过。**
- [ ] **Step 5: 提交。** 暂存这两个文件并执行 `git commit -m "功能：定义研究运行与快照模型"`。

### Task 2：实现交易日规划与版本化快照仓储

**Files:** Create `app/services/quant_research/research_calendar_service.py`, `app/services/quant_research/snapshot_repository.py`; Modify `app/core/database.py`; Test `tests/services/test_research_calendar_service.py`, `tests/services/test_quant_research_snapshot_repository.py`。

**Produces:** `plan_rebalances(start_date, end_date, frequency)`，以及 `create_run/update_run/upsert_snapshots/list_snapshot_dates/get_ranked_snapshot`。

- [ ] **Step 1: 写失败测试。**

```python
async def test_monthly_plan_uses_last_open_day_and_next_open_day(fake_calendar):
    plans = await ResearchCalendarService(fake_calendar).plan_rebalances(
        date(2024, 1, 1), date(2024, 2, 29), RebalanceFrequency.MONTHLY
    )
    assert [(x.signal_date, x.execution_date) for x in plans] == [
        (date(2024, 1, 31), date(2024, 2, 1)),
        (date(2024, 2, 29), date(2024, 3, 1)),
    ]
```

- [ ] **Step 2: 运行两个服务测试，确认服务尚不存在而失败。**
- [ ] **Step 3: 实现。** 月频取当月最后开市日，周频取当周最后开市日，成交日取其后第一个开市日；没有成交日则不生成计划。为快照建立唯一索引 `(strategy_version, data_version, signal_date, symbol)`，建立读取索引 `(strategy_version, data_version, signal_date, rank)`，并给运行建立 `(status, updated_at)` 索引。写入快照时同时保存信号日、计划成交日、排名与 `universe_mode`。
- [ ] **Step 4: 运行 `pytest tests/services/test_research_calendar_service.py tests/services/test_quant_research_snapshot_repository.py -v`，确认通过。**
- [ ] **Step 5: 提交。** 提交信息：`功能：保存版本化因子快照`。

### Task 3：固定点时数据口径并输出全量排名

**Files:** Modify `app/services/quant_research/data_snapshot_service.py`, `app/services/quant_research/research_service.py`; Test `tests/services/test_quant_research_snapshot_loading.py`, `tests/services/test_quant_research_service.py`。

**Produces:** `load_snapshot(signal_date, research_source="tushare")` 和 `score_snapshot(securities)`。

- [ ] **Step 1: 写失败测试。**

```python
def test_load_snapshot_filters_quotes_to_declared_source():
    quotes = FakeCollection([])
    asyncio.run(DataSnapshotService(make_database(quotes)).load_snapshot(date(2024, 3, 1), "tushare"))
    assert quotes.find_calls[0][0][0]["data_source"] == "tushare"

def test_score_snapshot_returns_rank_for_every_security():
    rows = ResearchService().score_snapshot([make_security("600000"), make_security("600001")])
    assert [row["rank"] for row in rows] == [1, 2]
```

- [ ] **Step 2: 运行相关服务测试，确认参数和方法不存在而失败。**
- [ ] **Step 3: 实现。** 日线查询增加研究源；财务查询只投影因子字段，并兼容 `YYYYMMDD`/ISO 公告日过滤到信号日，禁止全量读取。复用现有百分位评分，排序后写入从 1 开始的 `rank`，不截断 Top 30；每条结果加 `universe_mode="transitional"`。
- [ ] **Step 4: 运行 `pytest tests/services/test_quant_research_snapshot_loading.py tests/services/test_quant_research_service.py -v`，确认通过。**
- [ ] **Step 5: 提交。** 提交信息：`修复：固定研究快照数据口径`。

### Task 4：实现可恢复的批量研究运行

**Files:** Create `app/services/quant_research/research_run_service.py`; Modify `app/main.py`; Test `tests/services/test_research_run_service.py`。

**Produces:** `submit(request)`、`execute(run_id)`、`resume(run_id)`、`cancel(run_id)`、`get(run_id)`、`list_runs()`。

- [ ] **Step 1: 写失败测试。**

```python
async def test_run_checkpoints_after_each_signal_date(fake_services):
    service = ResearchRunService(**fake_services)
    run = await service.submit(make_request())
    await service.execute(run.run_id)
    saved = await service.get(run.run_id)
    assert saved.completed_dates == 2
    assert saved.status == ResearchRunStatus.SUCCEEDED

async def test_resume_skips_completed_dates(fake_services):
    service = ResearchRunService(**fake_services)
    run = await fake_services["repository"].create_run_with_completed_dates([date(2024, 1, 31)])
    await service.resume(run.run_id)
    assert fake_services["snapshot_service"].loaded_dates == [date(2024, 2, 29)]
```

- [ ] **Step 2: 运行 `pytest tests/services/test_research_run_service.py -v`，确认因服务不存在而失败。**
- [ ] **Step 3: 实现。** `submit()` 持久化所有日期计划并通过既有 `SchedulerService` 调度仅传 `run_id` 的一次性任务。每期依次更新阶段和心跳、读取点时输入、构建股票池、全量评分、写快照、写检查点；每期开始检查取消标记。单日错误写失败明细后继续，混合结果为 `partial_success`，全部失败为 `failed`。启动时把心跳超过十分钟的运行标为失败，错误为“服务中断，可从检查点恢复”。
- [ ] **Step 4: 运行服务测试，确认覆盖成功、部分成功、取消、恢复和陈旧心跳。**
- [ ] **Step 5: 提交。** 提交信息：`功能：支持可恢复的批量因子研究运行`。

### Task 5：提供运行与只读快照 API

**Files:** Modify `app/routers/quant_research.py`; Test `tests/routers/test_quant_research.py`。

**Produces:** `POST/GET /research-runs`、`GET /research-runs/{run_id}`、`POST /resume`、`POST /cancel`、`GET /snapshot-dates`、`GET /snapshots`。

- [ ] **Step 1: 写失败测试。**

```python
def test_preview_reads_snapshot_instead_of_computing(monkeypatch):
    monkeypatch.setattr("app.routers.quant_research.SnapshotRepository.get_ranked_snapshot", fake_snapshot)
    response = asyncio.run(preview_candidates(SnapshotPreviewRequest(signal_date=date(2024, 1, 31)), {"id": "user-1"}))
    assert response["data"]["candidates"][0]["rank"] == 1
```

- [ ] **Step 2: 运行路由测试，确认新 API 和只读语义未实现而失败。**
- [ ] **Step 3: 实现。** 旧 `candidate-preview` 保留为兼容读取默认版本快照；未构建时返回 404 和“该日期尚未构建因子快照”，严禁再调用 `load_snapshot()`。新快照查询要求策略、数据版本与日期，按排名最多返回 100 条。
- [ ] **Step 4: 运行 `pytest tests/routers/test_quant_research.py -v`，确认通过。**
- [ ] **Step 5: 提交。** 提交信息：`功能：提供研究运行与快照查询接口`。

### Task 6：改造策略研究页为进度控制台

**Files:** Modify `frontend/src/api/quantResearch.ts`, `frontend/src/views/QuantResearch/index.vue`; Test `tests/frontend/quantResearch.spec.ts`（仅在现有基建可用时创建）。

**Consumes:** Task 5 API。

- [ ] **Step 1: 写失败组件测试。**

```ts
it('只允许读取已构建日期的快照', async () => {
  mockSnapshotDates(['2024-01-31'])
  await mountResearchPage()
  expect(findDateOption('2024-02-29').disabled).toBe(true)
  await selectDate('2024-01-31')
  await click('查看候选股快照')
  expect(mockGetSnapshot).toHaveBeenCalled()
})
```

- [ ] **Step 2: 运行前端测试；若无测试脚本，运行 `npm run build` 并记录基建缺失。**
- [ ] **Step 3: 实现。** 按区间、月/周频率和强制重建创建运行，策略/数据源只读。当前运行卡片显示阶段、完成/总数、成功/失败/跳过、当前日期、心跳、预计剩余时间、错误、恢复和取消。运行中每三秒轮询，卸载清理计时器。将“生成候选股”改为“查看候选股快照”，日期只来自快照日期接口。
- [ ] **Step 4: 运行 `npm run build` 与可用组件测试，确认通过。**
- [ ] **Step 5: 提交。** 提交信息：`界面：展示研究运行进度与候选快照`。

### Task 7：端到端验收与使用文档

**Files:** Create `tests/integration/test_quant_research_batch_run.py`; Modify `docs/guides/quick-start-guide.md`。

- [ ] **Step 1: 写失败集成测试。**

```python
async def test_monthly_run_persists_two_snapshots_and_preview_is_read_only(client, seeded_research_data):
    run = await client.post("/api/quant-research/research-runs", json={"start_date": "2024-01-01", "end_date": "2024-02-29", "frequency": "monthly"})
    await execute_seeded_run(run.json()["data"]["run_id"])
    preview = await client.get("/api/quant-research/snapshots", params=seeded_snapshot_params())
    assert preview.json()["data"]["candidates"][0]["rank"] == 1
```

- [ ] **Step 2: 运行集成测试，确认当前流程未实现而失败。**
- [ ] **Step 3: 补齐。** 种子数据覆盖两个信号日、两个成交日、两只可用股票与一只公告日过晚的股票。快速开始指南说明创建月度运行、查看进度、恢复失败任务、查看快照与 `universe_mode="transitional"` 的限制。
- [ ] **Step 4: 运行完整后端测试集合与 `npm run build`，确认通过。**
- [ ] **Step 5: 提交。** 提交信息：`测试：验收批量因子研究流程`。

## 计划自检

- 固定数据源、版本、点时性、信号/成交日、检查点、恢复、进度和只读快照均有独立任务。
- 严格历史股票池是明确的数据建设前提，不会在第一版被伪装成已解决。
- 撮合与绩效分析被有意推迟，保证本批交付可独立验证。
