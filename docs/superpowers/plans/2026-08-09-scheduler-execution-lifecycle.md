# Scheduler Execution Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep each long-running scheduler execution in one accurate, live-updating lifecycle record.

**Architecture:** Scheduler progress updates continue to write `updated_at` as a heartbeat. Zombie detection uses that heartbeat, while completion callbacks close the existing running record regardless of duration. The scheduler UI refreshes an opened execution record by ID and calculates elapsed time until a terminal duration is stored.

**Tech Stack:** FastAPI, APScheduler, MongoDB/Motor, Vue 3, TypeScript, Vitest/Pytest.

## Global Constraints

- A task is stale only after 30 minutes without a heartbeat.
- Existing manual and scheduled execution history remains readable.
- Do not create duplicate terminal execution records for a completed long task.

---

### Task 1: Correct scheduler execution lifecycle persistence

**Files:**
- Modify: `app/services/scheduler_service.py:733-980`
- Test: `tests/services/test_scheduler_service.py`

**Interfaces:**
- Consumes: execution documents with `timestamp`, `updated_at`, `status`, and `job_id`.
- Produces: terminal documents with `completed_at` and `execution_time`.

- [ ] **Step 1: Write failing lifecycle tests**

```python
async def test_zombie_detection_uses_updated_at_and_preserves_duration():
    # A two-hour-old record with a current heartbeat stays running.
    # A record stale for over 30 minutes becomes failed with execution_time.

async def test_long_running_completion_closes_original_record_without_duplicate():
    # A running record older than five minutes is updated to success in place.
```

- [ ] **Step 2: Run the focused tests to verify RED**

Run: `python -m pytest tests/services/test_scheduler_service.py -k "zombie or long_running" -q`

Expected: failure because stale detection uses `timestamp` and completion uses a five-minute window.

- [ ] **Step 3: Implement heartbeat-based stale detection and terminal record closure**

```python
heartbeat = task.get("updated_at") or task["timestamp"]
execution_time = (now - task["timestamp"]).total_seconds()

existing_record = await db.scheduler_executions.find_one(
    {"job_id": job_id, "status": "running"}, sort=[("timestamp", -1)]
)
```

Set `completed_at`, `updated_at`, and `execution_time` whenever a record becomes terminal.

- [ ] **Step 4: Run focused scheduler tests to verify GREEN**

Run: `python -m pytest tests/services/test_scheduler_service.py -k "zombie or long_running" -q`

Expected: PASS.

- [ ] **Step 5: Commit backend lifecycle fix**

```powershell
git add app/services/scheduler_service.py tests/services/test_scheduler_service.py
git commit -m "fix: preserve long-running scheduler executions"
```

### Task 2: Refresh execution detail and display live duration

**Files:**
- Modify: `frontend/src/views/System/SchedulerManagement.vue:524-570, 879-955`
- Test: `frontend/src/views/System/__tests__/SchedulerManagement.spec.ts` or the established scheduler view test location.

**Interfaces:**
- Consumes: execution API response containing `_id`, status, timestamps, and optional `execution_time`.
- Produces: a detail dialog that updates every five seconds while open.

- [ ] **Step 1: Write failing UI test**

```ts
it('refreshes the selected execution while its detail dialog is open', async () => {
  // Open detail, advance five seconds, and assert the selected record is replaced.
})
```

- [ ] **Step 2: Run the focused UI test to verify RED**

Run: `npm run test -- SchedulerManagement`

Expected: failure because detail opening does not start refresh and selected data is never replaced.

- [ ] **Step 3: Implement detail polling and elapsed-time fallback**

```ts
const refreshCurrentExecution = async () => {
  const latest = executionList.value.find(item => item._id === currentExecution.value?._id)
  if (latest) currentExecution.value = latest
}
```

Start the timer when either execution history or detail is visible; stop it only when both are closed. Render `calculateRunningTime(timestamp)` when `execution_time` is absent.

- [ ] **Step 4: Run focused UI test to verify GREEN**

Run: `npm run test -- SchedulerManagement`

Expected: PASS.

- [ ] **Step 5: Commit UI lifecycle fix**

```powershell
git add frontend/src/views/System/SchedulerManagement.vue frontend/src/views/System/__tests__/SchedulerManagement.spec.ts
git commit -m "fix: refresh scheduler execution details"
```

### Task 3: Verify and deploy

**Files:**
- Modify: none
- Test: `tests/services/test_scheduler_service.py`, scheduler UI tests, and deployed scheduler API.

**Interfaces:**
- Consumes: built backend and frontend images.
- Produces: healthy development deployment and a correctly finalized execution record.

- [ ] **Step 1: Run all affected backend and frontend tests**

```powershell
python -m pytest tests/services/test_scheduler_service.py -q
npm run test -- SchedulerManagement
```

- [ ] **Step 2: Rebuild only backend and frontend and restart affected services**

```powershell
docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml build backend frontend
docker compose -p tradingagents-feature --env-file D:\songqiwang\trading\TradingAgents-CN\.env -f docker-compose.hub.nginx.yml -f docker-compose.local.yml up -d --force-recreate backend frontend nginx
```

- [ ] **Step 3: Verify health and execution record fields**

```powershell
Invoke-WebRequest -UseBasicParsing http://localhost:8080
```

Confirm the backend is healthy and a finished execution has one terminal record with `execution_time`.

- [ ] **Step 4: Commit any deployment-safe verification additions**

```powershell
git status --short
```
