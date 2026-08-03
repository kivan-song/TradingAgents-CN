# A 股策略模拟盘接入 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让已验证并发布的多因子策略在现有模拟盘中按周频/月频生成、执行并追溯自动订单。

**Architecture:** 把 `app/routers/paper.py` 中的交易执行逻辑抽为服务，保留手工订单 API。策略运行服务调用该服务并写入策略版本、快照、目标权重与调仓理由；APScheduler 在数据质量通过后触发策略运行。

**Tech Stack:** Python 3.10+、FastAPI、Motor/MongoDB、APScheduler、pytest、Vue 3、TypeScript、Element Plus。

## Global Constraints

- 只允许已发布、且有质量通过的可复现回测的策略运行。
- 自动与手工订单共用账户，但自动订单不覆盖手工订单。
- 初始模拟账户为 100,000 CNY；A 股采用整手、T+1、费用、涨跌停和停牌规则。
- 自动订单必须持久化策略版本、快照、信号/执行日期、目标权重、成交或拒绝原因。
- 不接入真实券商或实盘。

---

### Task 1: Extract reusable paper-order execution

**Files:**
- Create: `app/services/paper_trading_service.py`
- Modify: `app/routers/paper.py`
- Test: `tests/services/test_paper_trading_service.py`

**Interfaces:**
- Produces `PaperTradingService.place_order(user_id: str, request: PaperOrderRequest, metadata: dict | None = None) -> PaperOrderResult`.
- Existing `POST /api/paper/order` delegates to it without response changes.

- [ ] **Step 1: Write failing metadata-preservation test**

```python
async def test_strategy_metadata_is_stored_without_changing_accounting(fake_db):
    result = await PaperTradingService(fake_db).place_order(
        "user-1", PaperOrderRequest(code="600000", side="buy", quantity=100, market="CN"),
        metadata={"strategy_version_id": "v1", "snapshot_id": "snap-1"},
    )
    assert result.order["strategy_version_id"] == "v1"
```

- [ ] **Step 2: Run test to verify failure**

Run: `pytest tests/services/test_paper_trading_service.py -v`  
Expected: FAIL because the execution service does not exist.

- [ ] **Step 3: Extract router implementation**

Move account creation, price retrieval, fee calculation, T+1 availability and position/account mutation into `PaperTradingService`; retain the router’s Pydantic request/response shape. Add `metadata` only to trusted internal service calls and copy its known audit fields into the order/trade documents.

- [ ] **Step 4: Run regression tests**

Run: `pytest tests/services/test_paper_trading_service.py tests -k paper -v`  
Expected: PASS.

- [ ] **Step 5: Commit**

Run: `git add app/services/paper_trading_service.py app/routers/paper.py tests/services/test_paper_trading_service.py && git commit -m "refactor: extract paper trading service"`

### Task 2: Publish validated strategies and build target portfolios

**Files:**
- Modify: `app/models/quant_research.py`
- Modify: `app/services/quant_research/research_service.py`
- Create: `app/services/quant_research/strategy_run_service.py`
- Test: `tests/services/test_quant_strategy_run.py`

**Interfaces:**
- Produces `publish_strategy(user_id, strategy_version_id) -> PublishedStrategy`.
- Produces `StrategyRunService.create_target_portfolio(user_id, strategy_id, signal_date) -> StrategyRun`.

- [ ] **Step 1: Write failing publication and target test**

```python
async def test_only_published_strategy_generates_30_equal_weight_targets(fake_db):
    run = await StrategyRunService(fake_db).create_target_portfolio("user-1", "strategy-v1", date(2024, 6, 28))
    assert len(run.targets) == 30
    assert all(target.weight == pytest.approx(1 / 30) for target in run.targets)
```

- [ ] **Step 2: Run test to verify failure**

Run: `pytest tests/services/test_quant_strategy_run.py -v`  
Expected: FAIL because the run service does not exist.

- [ ] **Step 3: Implement publication gate and idempotent target creation**

Use statuses `draft`, `validated`, `published`, `paused`. Require a successful backtest and quality-passed snapshot for publication. Persist `quant_strategy_runs` with a unique `(strategy_id, signal_date)` index; exactly one run may be created for a strategy/date.

- [ ] **Step 4: Run tests**

Run: `pytest tests/services/test_quant_strategy_run.py -v`  
Expected: PASS for draft rejection, 30 equal targets and duplicate-run idempotency.

- [ ] **Step 5: Commit**

Run: `git add app/models/quant_research.py app/services/quant_research/research_service.py app/services/quant_research/strategy_run_service.py tests/services/test_quant_strategy_run.py && git commit -m "feat: publish quant strategies"`

### Task 3: Execute targets as auditable automatic orders

**Files:**
- Modify: `app/services/quant_research/strategy_run_service.py`
- Test: `tests/services/test_quant_strategy_execution.py`

**Interfaces:**
- Produces `StrategyRunService.execute_run(run_id: str, execution_date: date) -> StrategyRun`.
- Consumes `PaperTradingService.place_order(..., metadata=...)`.

- [ ] **Step 1: Write failing sell-first and limit-up test**

```python
async def test_execution_sells_before_buys_and_rejects_limit_up_buy(fake_db):
    run = await StrategyRunService(fake_db).execute_run("run-1", date(2024, 7, 1))
    assert run.orders[0].side == "sell"
    assert run.orders[-1].status == "rejected"
    assert run.orders[-1].reason == "limit_up"
```

- [ ] **Step 2: Run test to verify failure**

Run: `pytest tests/services/test_quant_strategy_execution.py -v`  
Expected: FAIL because automatic execution does not exist.

- [ ] **Step 3: Implement target-to-order execution**

Calculate target quantities from current equity and target weight, floor buys to 100 shares, sell first, then buy using post-sale cash. Check available price, T+1 quantity, suspension and price limit before each order. Persist every attempted action and reason; only eligible orders call `PaperTradingService` with full strategy metadata.

- [ ] **Step 4: Run tests**

Run: `pytest tests/services/test_quant_strategy_execution.py -v`  
Expected: PASS for lot rounding, insufficient cash, T+1, suspension, limit-up and limit-down cases.

- [ ] **Step 5: Commit**

Run: `git add app/services/quant_research/strategy_run_service.py tests/services/test_quant_strategy_execution.py && git commit -m "feat: execute quant strategies in paper accounts"`

### Task 4: Add scheduler, APIs and audit UI

**Files:**
- Create: `app/worker/quant_strategy_scheduler.py`
- Modify: `app/main.py`
- Modify: `app/routers/quant_research.py`
- Modify: `frontend/src/api/quantResearch.ts`
- Modify: `frontend/src/views/QuantResearch/index.vue`
- Modify: `frontend/src/views/PaperTrading/index.vue`
- Test: `tests/services/test_quant_strategy_scheduler.py`

**Interfaces:**
- Produces `run_quant_strategy_signal_job()` and `run_quant_strategy_execution_job()`.
- Produces authenticated strategy publish, pause and run-history APIs.

- [ ] **Step 1: Write failing scheduler safety test**

```python
async def test_signal_job_skips_when_quality_is_not_ready(monkeypatch):
    result = await run_quant_strategy_signal_job()
    assert result["created_runs"] == 0
    assert result["skipped_reason"] == "data_quality_not_ready"
```

- [ ] **Step 2: Run test to verify failure**

Run: `pytest tests/services/test_quant_strategy_scheduler.py -v`  
Expected: FAIL because job functions do not exist.

- [ ] **Step 3: Register safe jobs and present audit controls**

Register disabled-by-default jobs after data synchronization: a post-close signal job and a next-session execution job. Skip and record a precise reason if snapshot/quality is not ready. Add publish/pause controls after a successful backtest; show target holdings, next run date, filled/rejected orders and a strategy badge/link in the existing paper order history.

- [ ] **Step 4: Run checks**

Run: `pytest tests/services/test_quant_strategy_scheduler.py tests/services/test_quant_strategy_*.py -v`  
Expected: PASS.

Run: `cd frontend && npm run type-check && npm run build`  
Expected: both commands exit 0.

- [ ] **Step 5: Commit**

Run: `git add app/worker/quant_strategy_scheduler.py app/main.py app/routers/quant_research.py frontend/src/api/quantResearch.ts frontend/src/views/QuantResearch/index.vue frontend/src/views/PaperTrading/index.vue tests && git commit -m "feat: automate quant strategy paper runs"`

## Final verification

- [ ] Run: `pytest tests/services/test_paper_trading_service.py tests/services/test_quant_strategy_*.py -v`; expected PASS.
- [ ] Execute a monthly and weekly strategy twice against an unchanged snapshot; expect one run/date and no duplicate orders.
- [ ] Pause the strategy then submit a manual paper order; expect no automatic order and one successful manual order.
