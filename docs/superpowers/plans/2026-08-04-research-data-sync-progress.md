# 研究数据同步实时进度 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在策略研究页面显示历史日线和 PE/PB 回填的实时进度，刷新后仍能查看。

**Architecture:** 独立任务集合 `quant_research_sync_tasks` 保存研究数据准备任务。同步器通过进度回调更新任务，路由以单独 SSE 推送更新；页面卡片订阅 SSE，断线时每五秒查询。

**Tech Stack:** FastAPI、Motor/MongoDB、Redis Pub/Sub、SSE、Vue 3、TypeScript、Element Plus、pytest、Vite。

## Global Constraints

- 不接入现有个股分析任务中心或其集合。
- 类型仅为 `historical_quotes`、`historical_valuations`。
- 接口和事件流只允许当前任务所有者访问。
- 状态仅为 `queued`、`running`、`completed`、`failed`。
- 日线按股票数、估值按交易日数计算进度；不展示预计剩余时间。

---

### Task 1: 独立研究同步任务服务

**Files:**
- Create: `app/services/quant_research/sync_task_service.py`
- Create: `tests/services/test_quant_research_sync_task_service.py`

**Interfaces:** `ResearchSyncTaskService.create_task(kind, user_id, start_date, end_date)`, `start_task(task_id)`, `update_progress(task_id, processed_count, total_count, message)`, `complete_task(task_id, message)`, `fail_task(task_id, error)`, `get_task(task_id, user_id)`, `get_recent_tasks(user_id)`.

- [ ] **Step 1: Write failing persistence and publication tests**

```python
async def test_update_progress_persists_percentage_and_publishes_event():
    service = ResearchSyncTaskService(database=fake_database, redis=fake_redis)
    task = await service.create_task("historical_quotes", "user-1", "2024-01-01", "2024-06-28")
    updated = await service.update_progress(task["id"], 4, 10, "已同步 4/10 只股票")
    assert updated["progress"] == 40
    assert fake_redis.messages[-1][0] == f"quant_research_sync:{task['id']}"
```

- [ ] **Step 2: Run the new test**

Run: `& '.venv\Scripts\python.exe' -m pytest tests/services/test_quant_research_sync_task_service.py -q`

Expected: FAIL because `ResearchSyncTaskService` does not exist.

- [ ] **Step 3: Implement minimal persistence and publishing**

```python
async def update_progress(self, task_id, processed_count, total_count, message):
    progress = 0 if total_count == 0 else min(100, round(processed_count / total_count * 100))
    task = await self._update_and_read(task_id, {"status": "running", "processed_count": processed_count, "total_count": total_count, "progress": progress, "message": message})
    await self.redis.publish(f"quant_research_sync:{task_id}", json.dumps(task, ensure_ascii=False, default=str))
    return task
```

Use UUID ids, project UTC+8 timestamps, unique index on `id`, terminal states and stored error text.

- [ ] **Step 4: Verify and commit**

Run: `& '.venv\Scripts\python.exe' -m pytest tests/services/test_quant_research_sync_task_service.py -q`

Expected: PASS.

Commit: `git add app/services/quant_research/sync_task_service.py tests/services/test_quant_research_sync_task_service.py; git commit -m "feat: track research data sync tasks"`

### Task 2: 将同步器接入进度回调

**Files:**
- Modify: `app/services/quant_research/historical_quote_sync_service.py`
- Modify: `app/services/quant_research/valuation_sync_service.py`
- Modify: `app/worker/tushare_sync_service.py`
- Modify: `tests/services/test_quant_research_valuation_sync.py`
- Create: `tests/services/test_quant_research_historical_quote_sync.py`

**Interfaces:** `HistoricalQuoteSyncService.sync(start_date, end_date, progress_callback=None)` 和 `ValuationSyncService.sync(start_date, end_date, progress_callback=None)`；回调为 `async (processed_count, total_count, message) -> None`。

- [ ] **Step 1: Write failing valuation callback test**

```python
async def test_sync_reports_each_processed_trading_day():
    updates = []
    await service.sync("2024-01-01", "2024-01-05", progress_callback=record_update)
    assert updates[-1][:2] == (2, 2)
```

- [ ] **Step 2: Run it and confirm RED**

Run: `& '.venv\Scripts\python.exe' -m pytest tests/services/test_quant_research_valuation_sync.py::test_sync_reports_each_processed_trading_day -q`

Expected: FAIL because `sync` lacks `progress_callback`.

- [ ] **Step 3: Implement per-unit callbacks**

```python
for index, trade_date in enumerate(trading_days, start=1):
    # existing fetch and bulk write
    if progress_callback:
        await progress_callback(index, len(trading_days), f"已回填 {index}/{len(trading_days)} 个交易日的 PE/PB")
```

Add optional `progress_callback` to `TushareSyncService.sync_historical_data`, invoke after every stock, and forward it through the historical quote wrapper without changing existing callers.

- [ ] **Step 4: Write failing quote callback test, then implement forwarding**

```python
async def test_quote_sync_forwards_stock_progress_from_tushare_service():
    updates = []
    await HistoricalQuoteSyncService(get_service=fake_get_service).sync("2024-01-01", "2024-06-28", record_update)
    assert updates[-1][:2] == (3, 3)
```

- [ ] **Step 5: Verify and commit**

Run: `& '.venv\Scripts\python.exe' -m pytest tests/services/test_quant_research_valuation_sync.py tests/services/test_quant_research_historical_quote_sync.py -q`

Expected: PASS.

Commit: `git add app/services/quant_research/historical_quote_sync_service.py app/services/quant_research/valuation_sync_service.py app/worker/tushare_sync_service.py tests/services/test_quant_research_valuation_sync.py tests/services/test_quant_research_historical_quote_sync.py; git commit -m "feat: report research sync work progress"`

### Task 3: 任务 API 和独立事件流

**Files:**
- Modify: `app/routers/quant_research.py`
- Create: `tests/routers/test_quant_research_sync_tasks.py`

**Interfaces:** 启动接口返回 `{task_id, kind, status}`；新增 `GET /api/quant-research/sync-tasks/recent`、`GET /api/quant-research/sync-tasks/{task_id}`、`GET /api/quant-research/sync-tasks/{task_id}/events`。

- [ ] **Step 1: Write failing task-start and owner-isolation tests**

```python
def test_start_quote_sync_returns_task_identifier():
    response = asyncio.run(start_historical_quote_sync(request, BackgroundTasks(), {"id": "user-1"}))
    assert response["data"]["kind"] == "historical_quotes"
    assert response["data"]["task_id"]
```

- [ ] **Step 2: Run tests and confirm RED**

Run: `& '.venv\Scripts\python.exe' -m pytest tests/routers/test_quant_research_sync_tasks.py -q`

Expected: FAIL because the task routes do not exist.

- [ ] **Step 3: Implement task-aware background runners**

```python
async def run_quote_sync(task_id, start_date, end_date):
    tasks = ResearchSyncTaskService()
    try:
        await tasks.start_task(task_id)
        await HistoricalQuoteSyncService().sync(start_date, end_date, lambda done, total, message: tasks.update_progress(task_id, done, total, message))
        await tasks.complete_task(task_id, "历史日线同步完成")
    except Exception as error:
        await tasks.fail_task(task_id, str(error))
```

Create tasks before `BackgroundTasks`. Match the valuation runner. SSE uses `quant_research_sync:{task_id}`, emits the current record on connect, subsequent `progress` records, and a terminal `finished` record.

- [ ] **Step 4: Verify and commit**

Run: `& '.venv\Scripts\python.exe' -m pytest tests/routers/test_quant_research.py tests/routers/test_quant_research_sync_tasks.py -q`

Expected: PASS.

Commit: `git add app/routers/quant_research.py tests/routers/test_quant_research.py tests/routers/test_quant_research_sync_tasks.py; git commit -m "feat: expose research sync task progress"`

### Task 4: 研究页面实时任务卡

**Files:**
- Modify: `frontend/src/api/quantResearch.ts`
- Modify: `frontend/src/views/QuantResearch/index.vue`

**Interfaces:** `ResearchSyncTask` 类型、任务 API 客户端、EventSource 订阅与五秒查询回退。

- [ ] **Step 1: Add type and deliberately reference missing clients**

```ts
export interface ResearchSyncTask {
  id: string
  kind: 'historical_quotes' | 'historical_valuations'
  status: 'queued' | 'running' | 'completed' | 'failed'
  progress: number
  processed_count: number
  total_count: number
  message: string
  error: string | null
}
```

- [ ] **Step 2: Run typecheck and confirm RED**

Run: `Push-Location frontend; npx vue-tsc --noEmit; Pop-Location`

Expected: FAIL because task API methods are missing.

- [ ] **Step 3: Implement realtime cards**

```ts
const source = new EventSource(`/api/quant-research/sync-tasks/${task.id}/events`)
source.addEventListener('progress', event => applyTask(JSON.parse(event.data)))
source.addEventListener('finished', event => { applyTask(JSON.parse(event.data)); source.close() })
source.onerror = () => startFallbackPolling(task.id)
```

Cards show task type, dates, status, `el-progress`, processed/total, current message and failure text. Load recent tasks on mount. Stop sources and timers on unmount.

- [ ] **Step 4: Verify and commit**

Run: `Push-Location frontend; npx vue-tsc --noEmit; npx vite build; Pop-Location`

Expected: PASS.

Commit: `git add frontend/src/api/quantResearch.ts frontend/src/views/QuantResearch/index.vue; git commit -m "feat: show live research sync progress"`

### Task 5: 全量验证与本地部署

- [ ] **Step 1: Run research tests and diff check**

Run: `$tests = @(rg --files tests | Where-Object { $_ -match 'quant_research' }); & '.venv\Scripts\python.exe' -m pytest @tests -q; git diff --check`

Expected: all tests PASS and no diff errors.

- [ ] **Step 2: Build and recreate only affected services**

Run: `docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml build backend frontend`

Then: `docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml up -d --force-recreate backend frontend nginx`

Expected: backend, frontend and nginx recreated; MongoDB and Redis remain running.

- [ ] **Step 3: Verify deployment**

Run: `Invoke-WebRequest -UseBasicParsing http://localhost:8080/api/health; Invoke-WebRequest -UseBasicParsing http://localhost:8080/quant-research; git status --short`

Expected: both URLs return 200 and worktree is clean.
