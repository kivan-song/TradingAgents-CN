# Research Sync Initialization State Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ensure five-year research data initialization completes and validates in full before the scheduler switches to incremental synchronization.

**Architecture:** Remove the extra whole-market adjustment-factor prefetch. The initialization run processes available trading days newest-first, retaining the first batch's factors as the in-memory qfq base. A persisted initialization cursor advances only after each validated day, and the normal success watermark is written only after the final initialization day succeeds.

**Tech Stack:** Python 3.10, FastAPI, APScheduler, Motor/MongoDB, Tushare Pro, pytest.

## Global Constraints

- Do not issue standalone `adj_factor` prefetches during initialization.
- Each processed date uses the existing batched `daily` plus batched `adj_factor` path.
- `initialized` may become `true` only after every date in the fixed five-year range succeeds.
- Initialization failures preserve a cursor and must not expose an incremental watermark.

---

### Task 1: Model and persist the initialization cursor

**Files:**
- Modify: `app/services/quant_research/research_market_data_sync_service.py`
- Test: `tests/services/test_research_market_data_sync.py`

**Interfaces:**
- Produces: `ResearchMarketDataSyncService.initialization_state(latest_trading_day) -> dict` with `start_date`, `target_date`, and `next_end_date`.
- Produces: `ResearchMarketDataSyncService.pending_trading_days(latest_trading_day) -> list[str]` returning newest-first while `initialized` is false.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.asyncio
async def test_initialization_days_are_newest_first_and_state_is_not_incremental():
    service = ResearchMarketDataSyncService(database=fake_uninitialized_db, provider=fake_calendar)
    assert await service.pending_trading_days("2026-08-04") == ["2026-08-04", "2026-08-03"]
    assert (await service.get_state())["initialized"] is False

@pytest.mark.asyncio
async def test_interrupted_initialization_resumes_only_older_remaining_dates():
    service = ResearchMarketDataSyncService(database=fake_cursor_db, provider=fake_calendar)
    assert await service.pending_trading_days("2026-08-04") == ["2026-08-02", "2026-08-01"]
```

- [ ] **Step 2: Run the new tests and verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/services/test_research_market_data_sync.py -k "initialization_days_are_newest_first or interrupted_initialization" -q`

Expected: FAIL because pending dates are chronological and no cursor exists.

- [ ] **Step 3: Implement fixed-range cursor construction**

```python
state = await self.get_state()
if not state["initialized"]:
    target = state.get("initialization_target_date") or latest_trading_day
    start = state.get("initialization_start_date") or self.initialization_range(target)[0]
    end = state.get("initialization_next_end_date") or target
    days = await self.provider.get_open_trading_days(start, end)
    return list(reversed(days))
```

Persist `initialization_start_date`, `initialization_target_date`, and `initialization_next_end_date` before returning the first batch.

- [ ] **Step 4: Run the cursor tests and verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/services/test_research_market_data_sync.py -k "initialization_days_are_newest_first or interrupted_initialization" -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add app/services/quant_research/research_market_data_sync_service.py tests/services/test_research_market_data_sync.py
git commit -m "feat: persist research sync initialization cursor"
```

### Task 2: Complete initialization atomically and reuse the first factor batch

**Files:**
- Modify: `app/services/quant_research/research_market_data_sync_service.py`
- Modify: `app/worker/research_market_data_sync.py`
- Test: `tests/services/test_research_market_data_sync.py`
- Test: `tests/worker/test_research_market_data_sync.py`

**Interfaces:**
- Produces: `run_day(trade_date, *, advance_watermark: bool = True) -> dict`.
- Produces: `complete_initialization() -> None`.
- Consumes: the worker's newest-first initialization date list.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.asyncio
async def test_initialization_does_not_set_initialized_until_all_days_succeed():
    await run_research_market_data_sync(service=failing_second_day_service, latest_trading_day="2026-08-04")
    assert saved_states[-1]["initialized"] is False

@pytest.mark.asyncio
async def test_first_batched_day_sets_qfq_factor_base_without_prefetch():
    await service.sync_quotes_for_day("2026-08-04")
    assert service.latest_factor_by_symbol == {"000001": 4.0}
```

- [ ] **Step 2: Run tests and verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest tests/services/test_research_market_data_sync.py tests/worker/test_research_market_data_sync.py -k "does_not_set_initialized or factor_base_without_prefetch" -q`

Expected: FAIL because `run_day` currently sets `initialized=true` per day and initialization prefetch remains.

- [ ] **Step 3: Implement per-day cursor advancement and final commit**

```python
await service.run_day(day, advance_watermark=state["initialized"])
if not state["initialized"]:
    await service.advance_initialization_cursor(next_end_date)
if initialization_completed:
    await service.complete_initialization()
```

When the first batch frame is received and `latest_factor_by_symbol` is empty, build the factor map from that frame. Remove the `get_adj_factors_for_trade_date` call from `pending_trading_days`.

- [ ] **Step 4: Run the new tests and verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest tests/services/test_research_market_data_sync.py tests/worker/test_research_market_data_sync.py -k "does_not_set_initialized or factor_base_without_prefetch" -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add app/services/quant_research/research_market_data_sync_service.py app/worker/research_market_data_sync.py tests/services/test_research_market_data_sync.py tests/worker/test_research_market_data_sync.py
git commit -m "fix: complete research initialization before incremental sync"
```

### Task 3: Verify regression coverage and deploy the backend

**Files:**
- Verify: `tests/services/test_research_market_data_sync.py`
- Verify: `tests/worker/test_research_market_data_sync.py`

- [ ] **Step 1: Run service and worker regression suites separately**

Run: `.\.venv\Scripts\python.exe -m pytest tests/services/test_research_market_data_sync.py -q`

Run: `.\.venv\Scripts\python.exe -m pytest tests/worker/test_research_market_data_sync.py -q`

Expected: both pass; separate invocation avoids the repository's same-basename collection conflict.

- [ ] **Step 2: Run compilation and diff checks**

Run: `.\.venv\Scripts\python.exe -m py_compile app/services/quant_research/research_market_data_sync_service.py app/worker/research_market_data_sync.py`

Run: `git diff --check`

Expected: both exit 0.

- [ ] **Step 3: Build and deploy backend only**

```powershell
docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml build backend
docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml up -d --force-recreate backend
```

- [ ] **Step 4: Verify health and HTTP reachability**

Run: `docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml ps`

Run: `Invoke-WebRequest -Uri http://localhost:8080 -UseBasicParsing -TimeoutSec 20`

Expected: backend healthy and HTTP 200.
