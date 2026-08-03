# A 股多因子研究底座 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在当前项目中实现可复现的沪深主板多因子数据快照、股票池、因子评分、周频/月频回测和研究报告。

**Architecture:** 新建 `app/services/quant_research/` 作为研究域，读取现有 MongoDB 行情、财务和基础信息，保存不可变快照、策略版本与回测结果。新路由只负责认证和请求校验，Vue 页面通过独立 API 展示研究结果。

**Tech Stack:** Python 3.10+、FastAPI、Pydantic、Motor/MongoDB、pandas/numpy、pytest、Vue 3、TypeScript、Element Plus。

## Global Constraints

- 仅沪深主板普通股；排除创业板、科创板、ST、停牌、上市不足一年和数据不完整标的。
- Tushare Pro 主源、AKShare 兜底；运行必须保存数据来源和质量报告。
- 财务数据只能在 `ann_date <= signal_date` 时使用。
- 固定策略：ROE、经营现金流/净利润、PE、PB、20/60 日动量；三类等权，前 30 等权。
- 第一阶段只支持周频/月频；不接实盘、分钟数据、AI 决策或自动参数寻优。

---

### Task 1: Define contracts and immutable snapshot service

**Files:**
- Create: `app/models/quant_research.py`
- Create: `app/services/quant_research/__init__.py`
- Create: `app/services/quant_research/data_snapshot_service.py`
- Test: `tests/services/test_quant_research_data_snapshot.py`

**Interfaces:**
- Produces `RebalanceFrequency`, `BacktestRequest`, `DataQualityReport`, `SnapshotSecurity`.
- Produces `DataSnapshotService.create_snapshot(as_of: date) -> DataQualityReport` and `load_snapshot(snapshot_id: str) -> list[SnapshotSecurity]`.

- [ ] **Step 1: Write failing data-contract tests**

```python
def test_backtest_request_defaults_to_monthly_top_30():
    request = BacktestRequest(start_date="2022-01-01", end_date="2024-12-31")
    assert request.frequency is RebalanceFrequency.MONTHLY
    assert request.top_n == 30

async def test_snapshot_excludes_missing_prices_and_future_financials(fake_db):
    report = await DataSnapshotService(fake_db).create_snapshot(date(2024, 6, 28))
    assert report.included_count == 1
    assert report.excluded_by_reason["missing_required_data"] == 1
```

- [ ] **Step 2: Run the tests to verify failure**

Run: `pytest tests/services/test_quant_research_data_snapshot.py -v`  
Expected: FAIL because the contracts and service do not exist.

- [ ] **Step 3: Implement contracts, indexes and point-in-time snapshot creation**

```python
async def create_snapshot(self, as_of: date) -> DataQualityReport:
    prices = await self._load_daily_prices_through(as_of)
    financials = await self._load_financials_announced_by(as_of)
    securities, exclusions = self._join_and_validate(prices, financials, as_of)
    snapshot_id = self._snapshot_id(as_of, securities)
    await self.snapshots.replace_one({"snapshot_id": snapshot_id}, payload, upsert=True)
    return DataQualityReport(snapshot_id=snapshot_id, included_count=len(securities), excluded_by_reason=exclusions)
```

Create `quant_data_snapshots`, `quant_strategies`, `quant_backtests` and `quant_strategy_runs` indexes. Read historical prices from persisted history rather than current-only `market_quotes`, select the last financial record announced by the date, and record source plus all exclusion counts.

- [ ] **Step 4: Run the tests to verify success**

Run: `pytest tests/services/test_quant_research_data_snapshot.py -v`  
Expected: PASS, including identical snapshot IDs for unchanged inputs.

- [ ] **Step 5: Commit**

Run: `git add app/models/quant_research.py app/services/quant_research tests/services/test_quant_research_data_snapshot.py && git commit -m "feat: add quant research data snapshots"`

### Task 2: Build universe filters and fixed factor scoring

**Files:**
- Create: `app/services/quant_research/universe_service.py`
- Create: `app/services/quant_research/factor_service.py`
- Test: `tests/services/test_quant_research_universe.py`
- Test: `tests/services/test_quant_research_factors.py`

**Interfaces:**
- Produces `UniverseService.build(securities, as_of) -> UniverseResult`.
- Produces `FactorService.score(eligible) -> list[ScoredSecurity]` sorted descending by composite score.

- [ ] **Step 1: Write failing filter and score tests**

```python
def test_universe_excludes_growth_boards_st_new_listings_and_suspensions():
    result = UniverseService().build(securities, date(2024, 6, 28))
    assert [security.code for security in result.eligible] == ["600000"]

def test_score_rewards_quality_value_and_momentum():
    ranked = FactorService().score(eligible)
    assert ranked[0].code == "600000"
    assert ranked[0].composite_score > ranked[1].composite_score
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/services/test_quant_research_universe.py tests/services/test_quant_research_factors.py -v`  
Expected: FAIL because the services do not exist.

- [ ] **Step 3: Implement exact first-strategy rules**

```python
quality = mean(percentile(roe_ttm), percentile(operating_cashflow_to_net_income))
value = mean(100 - percentile(pe_ttm), 100 - percentile(pb))
momentum = mean(percentile(return_20d), percentile(return_60d))
composite = mean(quality, value, momentum)
```

Exclude codes with prefixes `300` and `688`, names/status containing ST, listings under 365 days, suspensions and invalid/non-positive PE or PB. Preserve the exclusion reason on every security.

- [ ] **Step 4: Run tests to verify success**

Run: `pytest tests/services/test_quant_research_universe.py tests/services/test_quant_research_factors.py -v`  
Expected: PASS.

- [ ] **Step 5: Commit**

Run: `git add app/services/quant_research/universe_service.py app/services/quant_research/factor_service.py tests/services/test_quant_research_universe.py tests/services/test_quant_research_factors.py && git commit -m "feat: add A-share factor scoring"`

### Task 3: Implement reproducible weekly and monthly backtests

**Files:**
- Create: `app/services/quant_research/backtest_service.py`
- Test: `tests/services/test_quant_research_backtest.py`

**Interfaces:**
- Produces `BacktestService.run(user_id: str, request: BacktestRequest) -> BacktestResult`.
- Persists equity series, benchmark series, holdings, filled/rejected trades and metrics under `backtest_id`.

- [ ] **Step 1: Write failing execution-rule tests**

```python
async def test_backtest_uses_next_session_and_100_share_lots(service):
    result = await service.run("user-1", BacktestRequest(start_date="2024-01-01", end_date="2024-02-29"))
    assert result.trades[0].signal_date.isoformat() == "2024-01-31"
    assert result.trades[0].execution_date.isoformat() == "2024-02-01"
    assert result.trades[0].quantity % 100 == 0
```

- [ ] **Step 2: Run test to verify failure**

Run: `pytest tests/services/test_quant_research_backtest.py -v`  
Expected: FAIL because `BacktestService` does not exist.

- [ ] **Step 3: Implement rebalance, cost and trading constraints**

```python
def target_quantity(target_value: float, execution_price: float) -> int:
    return int(target_value // execution_price // 100) * 100

def should_rebalance(session: date, frequency: RebalanceFrequency) -> bool:
    return is_first_trading_day_of_week(session) if frequency == RebalanceFrequency.WEEKLY else is_first_trading_day_of_month(session)
```

Use next trading-day execution, sell before buy, configured commission/minimum commission/sell stamp duty/slippage, and defer buys at limit-up, sells at limit-down, and all suspended orders. Compute annualized return, benchmark return, maximum drawdown, Sharpe, turnover and win rate.

- [ ] **Step 4: Run tests to verify success**

Run: `pytest tests/services/test_quant_research_backtest.py -v`  
Expected: PASS for weekly/monthly calendar, fees, lot rounding, suspension and price-limit cases.

- [ ] **Step 5: Commit**

Run: `git add app/services/quant_research/backtest_service.py tests/services/test_quant_research_backtest.py && git commit -m "feat: add multifactor backtesting"`

### Task 4: Add authenticated API and research workspace

**Files:**
- Create: `app/services/quant_research/research_service.py`
- Create: `app/routers/quant_research.py`
- Modify: `app/main.py`
- Create: `frontend/src/api/quantResearch.ts`
- Create: `frontend/src/views/QuantResearch/index.vue`
- Modify: `frontend/src/router/index.ts`
- Modify: `frontend/src/components/Layout/SidebarMenu.vue`
- Test: `tests/routers/test_quant_research.py`

**Interfaces:**
- Produces `GET /api/quant-research/data-status`, `GET /api/quant-research/strategy`, `POST /api/quant-research/backtests`, `GET /api/quant-research/backtests/{backtest_id}`.

- [ ] **Step 1: Write failing authenticated route test**

```python
def test_create_backtest_returns_saved_result(client, auth_headers):
    response = client.post("/api/quant-research/backtests", headers=auth_headers, json={
        "start_date": "2022-01-01", "end_date": "2024-12-31", "frequency": "monthly"
    })
    assert response.status_code == 200
    assert response.json()["data"]["backtest_id"]
```

- [ ] **Step 2: Run route test to verify failure**

Run: `pytest tests/routers/test_quant_research.py -v`  
Expected: FAIL with 404.

- [ ] **Step 3: Implement routes and UI**

```python
@router.post("/backtests")
async def create_backtest(request: BacktestRequest, user: dict = Depends(get_current_user)):
    return ok((await get_research_service().run_backtest(user["id"], request)).model_dump())
```

Register the router in `app/main.py`. Add an authenticated `策略研究` route/page that shows data status, the fixed strategy definition, start/end/frequency controls, metrics, equity vs. benchmark, holdings and trade/rejection details.

- [ ] **Step 4: Run backend and frontend checks**

Run: `pytest tests/services/test_quant_research_*.py tests/routers/test_quant_research.py -v`  
Expected: PASS.

Run: `cd frontend && npm run type-check && npm run build`  
Expected: both commands exit 0.

- [ ] **Step 5: Commit**

Run: `git add app/main.py app/routers/quant_research.py app/services/quant_research frontend/src/api/quantResearch.ts frontend/src/views/QuantResearch frontend/src/router/index.ts frontend/src/components/Layout/SidebarMenu.vue tests && git commit -m "feat: add quant research workspace"`

## Final verification

- [ ] Run: `pytest tests/services/test_quant_research_*.py tests/routers/test_quant_research.py -v`; expected PASS.
- [ ] Run the same weekly and monthly backtest twice on an unchanged snapshot; expect identical holdings, trades and equity series.
- [ ] Request a research API without authentication; expect 401/403.
