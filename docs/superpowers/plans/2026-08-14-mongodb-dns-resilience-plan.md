# MongoDB 瞬时 DNS 故障韧性实施计划

> **供智能体执行：** 必须使用 `superpowers:subagent-driven-development` 或 `superpowers:executing-plans` 按任务逐项实施。每一步使用复选框跟踪，并在每个任务结束时完成独立验证。

**目标：** 让短暂的 Docker 内置 DNS/MongoDB 连接故障不会导致回测失败状态丢失或留下僵尸运行记录。

**架构：** 新增一个只处理连接类异常的异步重试工具；回测服务用它保护任务读取、阶段状态写入和整个无副作用计算过程，并用心跳与超时回收识别异常退出的任务。API 保留轻量存活检查，新增真正检查 MongoDB/Redis 的就绪检查，Docker backend healthcheck 改用就绪接口。

**技术栈：** Python 3.10、FastAPI、Motor/PyMongo、pytest、Docker Compose。

## 全局约束

- MongoDB 地址继续使用 `mongodb:27017`，不得改为固定 IP、`localhost` 或宿主机地址。
- 不删除 MongoDB/Redis 数据卷，不执行 `docker compose down -v`。
- 只对 `ServerSelectionTimeoutError`、`AutoReconnect`、`ConnectionFailure` 重试，业务校验异常不重试。
- 所有新增代码、测试名称、日志和提交信息使用中文。
- 默认 MongoDB 服务器选择超时为 30000 毫秒；默认最多 4 次尝试，退避间隔为 1、2、4 秒。

---

### 任务 1：新增可测试的异步连接重试工具

**文件：**
- 创建：`app/core/async_retry.py`
- 创建：`tests/core/test_async_retry.py`

**接口：**
- 提供 `async_retry(operation, retryable_exceptions, max_attempts, initial_delay_seconds, operation_name)`。
- `operation` 是无参数异步可调用对象；成功时返回其结果；达到尝试上限时抛出最后一次连接类异常。

- [ ] **步骤 1：先写失败测试**

```python
@pytest.mark.asyncio
async def test_async_retry在第三次连接异常后成功返回结果(monkeypatch):
    attempts = 0

    async def operation():
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectionFailure("暂时不可用")
        return "成功"

    delays = []
    monkeypatch.setattr(asyncio, "sleep", lambda delay: delays.append(delay))

    result = await async_retry(
        operation,
        retryable_exceptions=(ConnectionFailure,),
        max_attempts=4,
        initial_delay_seconds=1,
        operation_name="测试操作",
    )

    assert result == "成功"
    assert attempts == 3
    assert delays == [1, 2]
```

另写两个测试：业务 `ValueError` 只调用一次并直接抛出；连接异常达到 2 次上限时抛出最后一次异常。

- [ ] **步骤 2：运行测试确认按预期失败**

运行：`pytest tests/core/test_async_retry.py -q`

预期：因 `app/core/async_retry.py` 尚不存在而失败。

- [ ] **步骤 3：实现最小重试逻辑**

```python
async def async_retry(operation, *, retryable_exceptions, max_attempts,
                      initial_delay_seconds, operation_name):
    if max_attempts < 1:
        raise ValueError("重试次数必须大于零")
    for attempt in range(max_attempts):
        try:
            return await operation()
        except retryable_exceptions:
            if attempt + 1 == max_attempts:
                raise
            await asyncio.sleep(initial_delay_seconds * (2 ** attempt))
    raise RuntimeError("重试流程异常结束")
```

记录每次重试的操作名、当前次数和异常类型，不记录连接字符串中的密码。

- [ ] **步骤 4：运行测试确认通过**

运行：`pytest tests/core/test_async_retry.py -q`

预期：全部通过。

- [ ] **步骤 5：提交**

```powershell
git add app/core/async_retry.py tests/core/test_async_retry.py
git commit -m "新增异步数据库连接重试工具"
```

### 任务 2：增强 MongoDB 客户端配置和数据库就绪接口

**文件：**
- 修改：`app/core/config.py` 的 MongoDB 超时配置段
- 修改：`app/core/database.py` 的异步/同步 MongoClient 初始化参数
- 修改：`app/routers/health.py` 的 `/readyz`
- 修改：`tests/core/test_database_health.py`

**接口：**
- 新增配置：`MONGO_RETRY_ATTEMPTS=4`、`MONGO_RETRY_BACKOFF_SECONDS=1.0`。
- `/api/health` 保持现有进程存活响应。
- `/api/readyz` 执行 MongoDB 和 Redis ping；全部健康返回 HTTP 200，否则返回 HTTP 503，并包含各依赖状态。

- [ ] **步骤 1：先写失败测试**

测试 `readyz` 在伪造数据库健康状态为 unhealthy 时把响应状态码设为 503；在两个依赖 healthy 时返回 200。测试还断言 `MONGO_SERVER_SELECTION_TIMEOUT_MS` 默认值为 30000。

- [ ] **步骤 2：运行测试确认失败**

运行：`pytest tests/core/test_database_health.py -q`

预期：现有 `/readyz` 永远返回 200，故 unhealthy 场景失败。

- [ ] **步骤 3：实现最小改动**

在配置中把服务器选择超时默认值改为 30000，并增加重试参数。两个 MongoClient 初始化点都显式传入：

```python
serverSelectionTimeoutMS=settings.MONGO_SERVER_SELECTION_TIMEOUT_MS,
connectTimeoutMS=settings.MONGO_CONNECT_TIMEOUT_MS,
socketTimeoutMS=settings.MONGO_SOCKET_TIMEOUT_MS,
retryReads=True,
retryWrites=True,
```

在 `readyz` 中调用 `get_database_health()`，根据两个依赖的 `status` 计算 `ready`，通过 `Response.status_code = 503` 表达未就绪；不要改变 `/api/health`。

- [ ] **步骤 4：运行测试确认通过**

运行：`pytest tests/core/test_database_health.py -q`

预期：全部通过。

- [ ] **步骤 5：提交**

```powershell
git add app/core/config.py app/core/database.py app/routers/health.py tests/core/test_database_health.py
git commit -m "完善MongoDB重试配置和数据库就绪检查"
```

### 任务 3：保护回测状态、计算重试与僵尸回收

**文件：**
- 修改：`app/services/quant_research/backtest_run_service.py`
- 修改：`app/models/quant_research.py` 的 `BacktestRunDetail`
- 修改：`tests/services/test_quant_research_backtest_run_service.py`

**接口：**
- `BacktestRunService` 使用 MongoDB 连接类异常集合 `(ServerSelectionTimeoutError, AutoReconnect, ConnectionFailure)`。
- `execute()` 对任务读取、阶段状态更新和 `_run_unlocked()` 使用有限重试；`ValueError` 等业务错误不重试。
- 新增 `heartbeat_at` 字段和定时心跳；默认每 30 秒刷新一次。
- 新增 `recover_stale_backtests()`，只把超过配置阈值且没有完成时间的 `running` 记录改成 `failed`，错误码为 `stale_backtest_recovered`。旧记录没有 `heartbeat_at` 时使用 `started_at`。

- [ ] **步骤 1：先写失败测试**

增加以下测试：

```python
def test_execute在状态回写第一次连接失败后重试并最终成功(monkeypatch):
    backtests = FailingOnceUpdateBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    service = BacktestRunService(
        {"stock_daily_quotes": None, "quant_research_runs": None,
         "quant_research_factor_snapshots": None, "quant_research_backtests": backtests},
        redis_service=LockingRedisService("lock-token"),
        mongo_retry_attempts=2,
        mongo_retry_backoff_seconds=0,
    )

    async def failed_backtest(_research_run_id):
        raise ValueError("测试业务异常")

    monkeypatch.setattr(service, "_run_unlocked", failed_backtest)
    asyncio.run(service.execute("backtest-1"))

    assert backtests.update_attempts >= 2
    assert backtests.task["status"] == "failed"


def test_execute在加载市场数据遇到连接失败后重试整个无副作用计算(monkeypatch):
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    service = BacktestRunService(
        {"stock_daily_quotes": None, "quant_research_runs": None,
         "quant_research_factor_snapshots": None, "quant_research_backtests": backtests},
        redis_service=LockingRedisService("lock-token"),
        mongo_retry_attempts=2,
        mongo_retry_backoff_seconds=0,
    )
    attempts = 0

    async def flaky_backtest(_research_run_id):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise AutoReconnect("mongodb 名称暂时无法解析")
        return {"metrics": {"fill_count": 0}}

    monkeypatch.setattr(service, "_run_unlocked", flaky_backtest)
    asyncio.run(service.execute("backtest-1"))

    assert attempts == 2
    assert backtests.task["status"] == "succeeded"


def test_recover_stale_backtests只回收超时运行记录():
    now = datetime.now(timezone.utc)
    backtests = RecoverableBacktestsCollection([
        {"backtest_id": "stale", "status": "running",
         "started_at": now - timedelta(hours=2), "heartbeat_at": now - timedelta(hours=2),
         "finished_at": None},
        {"backtest_id": "fresh", "status": "running",
         "started_at": now, "heartbeat_at": now, "finished_at": None},
        {"backtest_id": "queued", "status": "queued", "started_at": None},
    ])
    service = BacktestRunService(
        {"quant_research_backtests": backtests, "quant_research_runs": None,
         "quant_research_factor_snapshots": None, "stock_daily_quotes": None},
        stale_timeout_seconds=3600,
    )

    asyncio.run(service.recover_stale_backtests(now=now))

    assert backtests.by_id("stale")["status"] == "failed"
    assert backtests.by_id("stale")["error_summary"] == "stale_backtest_recovered"
    assert backtests.by_id("fresh")["status"] == "running"
    assert backtests.by_id("queued")["status"] == "queued"
```

同时更新测试用 Mongo 假集合，支持 `update_many` 和记录 `heartbeat_at`，不改变现有测试的断言语义。

- [ ] **步骤 2：运行回测服务测试确认失败**

运行：`pytest tests/services/test_quant_research_backtest_run_service.py -q`

预期：新增的重试和僵尸回收测试失败，说明当前实现尚未具备这些行为。

- [ ] **步骤 3：实现最小代码**

1. 在服务中增加 `_retry_mongo()`，调用任务 1 的 `async_retry`。
2. 将 `get()`、`create_task()`、`list_for_research_run()`、状态 `update_one()` 和 `_run_unlocked()` 包装在 `_retry_mongo()` 中。
3. 在进入 `running` 后创建心跳协程，`finally` 中先取消并等待心跳任务，再释放 Redis 锁；心跳更新失败只记录日志，不覆盖主任务异常。
4. 在列表和创建任务前调用 `recover_stale_backtests()`，使用 `heartbeat_at` 或兼容的 `started_at` 判断超时。
5. `except` 中保存原始异常摘要；失败状态回写失败时单独记录状态回写错误，不能替换原始日志。
6. `BacktestRunDetail` 增加 `heartbeat_at: datetime | None`。

- [ ] **步骤 4：运行回测服务测试确认通过**

运行：`pytest tests/services/test_quant_research_backtest_run_service.py -q`

预期：现有测试和新增测试全部通过。

- [ ] **步骤 5：运行相关回归测试**

运行：`pytest tests/services/test_quant_research_backtest_run_service.py tests/routers/test_quant_research.py -q`

预期：退出码为 0。

- [ ] **步骤 6：提交**

```powershell
git add app/services/quant_research/backtest_run_service.py app/models/quant_research.py tests/services/test_quant_research_backtest_run_service.py
git commit -m "增强回测任务的数据库重试和僵尸回收"
```

### 任务 4：更新 Compose 就绪检查并完成 Docker 验证

**文件：**
- 修改：`docker-compose.yml` backend healthcheck
- 修改：`docker-compose.hub.nginx.yml` backend healthcheck
- 修改：`docker-compose.local.yml` backend 环境覆盖项

**接口：**
- backend healthcheck 使用 `http://localhost:8000/api/readyz`。
- feature 本地覆盖显式设置 `MONGO_SERVER_SELECTION_TIMEOUT_MS: "30000"`，不修改外部 `.env` 文件。

- [ ] **步骤 1：先执行静态配置检查**

运行：

```powershell
docker compose -p tradingagents-feature -f docker-compose.hub.nginx.yml -f docker-compose.local.yml config
```

预期：合并配置中 backend healthcheck 为 `/api/readyz`，MongoDB 服务仍使用 `mongodb:27017`，且没有新增数据卷删除操作。

- [ ] **步骤 2：修改 Compose 配置**

只替换 backend healthcheck URL，并在本地覆盖文件增加：

```yaml
environment:
  MONGO_SERVER_SELECTION_TIMEOUT_MS: "30000"
```

- [ ] **步骤 3：构建并部署受影响的 backend 服务**

使用当前 feature worktree 的 Compose 文件、当前 `.env` 和项目名 `tradingagents-feature`，只重建 backend；MongoDB、Redis、frontend、nginx 不重建，不删除卷。

- [ ] **步骤 4：验证 Docker 服务**

运行：

```powershell
docker compose -p tradingagents-feature -f docker-compose.hub.nginx.yml -f docker-compose.local.yml ps
docker exec tradingagents-feature-backend python -c "import socket; print(socket.gethostbyname('mongodb'))"
curl.exe -fsS http://localhost:8080/api/readyz
```

预期：backend、MongoDB、Redis、frontend、nginx 均为 healthy；解析得到当前 MongoDB 容器 IP；就绪接口 HTTP 200。

- [ ] **步骤 5：执行 Docker 内测试**

运行后端测试容器命令，至少覆盖任务 1～3 的测试文件，并检查 backend 日志没有启动异常。随后执行 100 次 `mongodb:27017` 解析/TCP 连通性检查。

- [ ] **步骤 6：提交**

```powershell
git add docker-compose.yml docker-compose.hub.nginx.yml docker-compose.local.yml
git commit -m "将Docker后端健康检查切换为数据库就绪检查"
```

### 任务 5：最终验证和交付

**文件：**
- 不新增代码文件

- [ ] **步骤 1：运行完整相关测试**

运行：`pytest tests/core tests/services/test_quant_research_backtest_run_service.py tests/routers/test_quant_research.py -q`

预期：退出码为 0。

- [ ] **步骤 2：检查工作树和提交记录**

运行：`git status --short --branch`、`git log -5 --oneline`。

预期：只包含本次中文提交，工作树干净。

- [ ] **步骤 3：输出交付信息**

交付内容必须包含：分支名、基线分支、最终提交哈希、测试结果、已部署服务、Docker Compose 项目名、`http://localhost:8080/api/readyz` 检查结果。
