import asyncio
from datetime import date

import pytest

from app.routers.quant_research import create_backtest
from app.routers.quant_research import BacktestRunRequest
from app.services.quant_research.backtest_run_service import (
    BacktestAlreadyRunningError,
    BacktestRunService,
)
import app.services.quant_research.backtest_run_service as backtest_run_module


class CursorThatRequiresBatchIteration:
    def __init__(self, rows):
        self.rows = rows
        self.batch_size_value = None

    def batch_size(self, value):
        self.batch_size_value = value
        return self

    async def to_list(self, _limit):
        raise AssertionError("行情读取不得调用无限制 to_list")

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for row in self.rows:
            yield row


class QuotesCollection:
    def __init__(self, cursor):
        self.cursor = cursor

    def find(self, _query, _projection):
        return self.cursor


class LockingRedisService:
    def __init__(self, lock_value):
        self.lock_value = lock_value
        self.acquire_calls = []
        self.release_calls = []

    async def acquire_lock(self, key, timeout):
        self.acquire_calls.append((key, timeout))
        return self.lock_value

    async def release_lock(self, key, value):
        self.release_calls.append((key, value))


class RunsCollection:
    def __init__(self, result=None):
        self.result = result
        self.called = False

    async def find_one(self, _query, _projection):
        self.called = True
        return self.result


def test_load_market_data_consumes_cursor_in_batches():
    cursor = CursorThatRequiresBatchIteration(
        [
            {
                "trade_date": "2024-01-02",
                "code": "600000.SH",
                "raw_open": 10,
                "raw_close": 10.5,
                "updated_at": "2024-02-01T00:00:00+00:00",
            },
            {
                "trade_date": "2024-01-03",
                "symbol": "000001.SZ",
                "raw_open": 11,
                "raw_close": 11.5,
                "updated_at": "2024-02-02T00:00:00+00:00",
            },
        ]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": QuotesCollection(cursor),
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    trading_days, prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31))
    )

    assert cursor.batch_size_value > 0
    assert trading_days == [date(2024, 1, 2), date(2024, 1, 3)]
    assert prices[date(2024, 1, 2)]["600000"]["raw_close"] == 10.5
    assert prices[date(2024, 1, 3)]["000001"]["raw_open"] == 11
    assert version == {
        "status": "verified",
        "source": "tushare",
        "covered_start": "2024-01-01",
        "covered_end": "2024-01-31",
        "maximum_updated_at": "2024-02-02T00:00:00+00:00",
    }


def test_backtest_run_rejects_same_research_run_when_lock_is_held():
    runs = RunsCollection()
    redis_service = LockingRedisService(None)
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": runs,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        },
        redis_service=redis_service,
    )

    with pytest.raises(BacktestAlreadyRunningError):
        asyncio.run(service.run("run-1"))

    assert runs.called is False
    assert redis_service.release_calls == []


def test_backtest_run_releases_lock_when_execution_fails():
    runs = RunsCollection()
    redis_service = LockingRedisService("lock-token")
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": runs,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        },
        redis_service=redis_service,
    )

    with pytest.raises(KeyError, match="research_run_not_found"):
        asyncio.run(service.run("run-1"))

    assert redis_service.release_calls == [
        ("quant-research:backtest-lock:run-1", "lock-token")
    ]


def test_backtest_run_uses_application_redis_client_by_default(monkeypatch):
    runs = RunsCollection()
    application_redis_client = object()
    observed_clients = []

    class FakeRedisService:
        def __init__(self, client):
            observed_clients.append(client)

        async def acquire_lock(self, _key, timeout):
            return "lock-token"

        async def release_lock(self, _key, _value):
            return None

    monkeypatch.setattr(
        backtest_run_module,
        "get_redis_client",
        lambda: application_redis_client,
        raising=False,
    )
    monkeypatch.setattr(backtest_run_module, "RedisService", FakeRedisService)
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": runs,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    with pytest.raises(KeyError, match="research_run_not_found"):
        asyncio.run(service.run("run-1"))

    assert observed_clients == [application_redis_client]


def test_create_backtest_returns_conflict_when_lock_is_held(monkeypatch):
    class FakeBacktestService:
        async def run(self, _research_run_id):
            raise BacktestAlreadyRunningError("run-1")

    monkeypatch.setattr(
        "app.routers.quant_research._backtest_service",
        lambda: FakeBacktestService(),
    )

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            create_backtest(
                BacktestRunRequest(research_run_id="run-1"),
                {"id": "user-1"},
            )
        )

    assert error.value.status_code == 409
