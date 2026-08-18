import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest
from bson import BSON, ObjectId
from pymongo.errors import AutoReconnect, ServerSelectionTimeoutError

from app.services.quant_research.backtest_run_service import (
    BacktestAlreadyRunningError,
    BacktestRunService,
    BacktestTaskAlreadyActiveError,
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
        self.find_args = None

    def find(self, query, projection):
        self.find_args = (query, projection)
        return self.cursor


class LockingRedisService:
    def __init__(self, lock_value):
        self.lock_value = lock_value
        self.acquire_calls = []
        self.release_calls = []
        self.pending_tasks_at_release = None

    async def acquire_lock(self, key, timeout):
        self.acquire_calls.append((key, timeout))
        return self.lock_value

    async def release_lock(self, key, value):
        current = asyncio.current_task()
        self.pending_tasks_at_release = [
            task
            for task in asyncio.all_tasks()
            if task is not current and not task.done()
        ]
        self.release_calls.append((key, value))


class RunsCollection:
    def __init__(self, result=None, failures=None, events=None):
        self.result = result
        self.called = False
        self.failures = list(failures or [])
        self.find_attempts = 0
        self.events = events

    async def find_one(self, _query, _projection):
        self.called = True
        self.find_attempts += 1
        if self.events is not None:
            self.events.append("run_find")
        if self.failures:
            raise self.failures.pop(0)
        return self.result


class BacktestsCollection:
    def __init__(
        self,
        rows=None,
        *,
        insert_failures=None,
        list_failures=None,
        events=None,
    ):
        self.rows = rows or []
        self.inserted = []
        self.insert_failures = list(insert_failures or [])
        self.list_failures = list(list_failures or [])
        self.insert_attempts = 0
        self.list_attempts = 0
        self.events = events
        self.update_many_calls = []
        self.by_id = {
            row["backtest_id"]: row
            for row in self.rows
            if "backtest_id" in row
        }

    async def insert_one(self, document):
        self.insert_attempts += 1
        if self.events is not None:
            self.events.append("insert")
        if self.insert_failures:
            raise self.insert_failures.pop(0)
        document["_id"] = ObjectId()
        self.inserted.append(document)

    def find(self, query, projection):
        assert query == {"research_run_id": "run-1"}
        assert projection == {"_id": 0}
        if self.events is not None:
            self.events.append("list_find")
        self.cursor = BacktestsCursor(self.rows, owner=self)
        return self.cursor

    async def update_many(self, query, update):
        if self.events is not None:
            self.events.append("recover")
        self.update_many_calls.append((query, update))
        for row in self.rows:
            if self._matches(row, query):
                row.update(update["$set"])

    @classmethod
    def _matches(cls, row, query):
        for field, expected in query.items():
            if field == "$or":
                if not any(cls._matches(row, branch) for branch in expected):
                    return False
                continue
            if isinstance(expected, dict):
                if "$lt" in expected:
                    actual = row.get(field)
                    if actual is None or actual >= expected["$lt"]:
                        return False
                if "$exists" in expected and (field in row) is not expected["$exists"]:
                    return False
                continue
            if row.get(field) != expected:
                return False
        return True


class BacktestsCursor:
    def __init__(self, rows, owner=None):
        self.rows = rows
        self.owner = owner
        self.sort_args = None

    def sort(self, field, direction):
        self.sort_args = (field, direction)
        return self

    async def to_list(self, _limit):
        if self.owner is not None:
            self.owner.list_attempts += 1
            if self.owner.list_failures:
                raise self.owner.list_failures.pop(0)
        return self.rows


class ActiveTaskConstrainedBacktestsCollection(BacktestsCollection):
    async def insert_one(self, document):
        from pymongo.errors import DuplicateKeyError

        await asyncio.sleep(0)
        if any(
            item["research_run_id"] == document["research_run_id"]
            and item["status"] in {"queued", "running"}
            for item in self.rows
        ):
            raise DuplicateKeyError("active backtest task already exists")
        self.rows.append(document)
        self.inserted.append(document)


class ExecutableBacktestsCollection:
    def __init__(self, task, update_failures=None, find_failures=None):
        self.task = dict(task)
        self.updates = []
        self.update_attempts = 0
        self.update_failures = list(update_failures or [])
        self.find_attempts = 0
        self.find_failures = list(find_failures or [])
        self.heartbeat_seen = asyncio.Event()
        self.by_id = {self.task["backtest_id"]: self.task}

    async def find_one(self, query, _projection):
        assert query == {"backtest_id": self.task["backtest_id"]}
        self.find_attempts += 1
        if self.find_failures:
            raise self.find_failures.pop(0)
        return dict(self.task)

    async def update_one(self, query, update, upsert=False):
        is_heartbeat = "heartbeat_at" in update["$set"]
        if is_heartbeat:
            assert query == {
                "backtest_id": self.task["backtest_id"],
                "status": "running",
                "finished_at": None,
            }
        else:
            assert query == {"backtest_id": self.task["backtest_id"]}
        assert upsert is False
        self.update_attempts += 1
        if self.update_failures:
            raise self.update_failures.pop(0)
        self.updates.append(update)
        self.task.update(update["$set"])
        if is_heartbeat:
            self.heartbeat_seen.set()


class HeartbeatFailingBacktestsCollection(ExecutableBacktestsCollection):
    def __init__(self, task):
        super().__init__(task)
        self.heartbeat_attempts = 0
        self.heartbeat_exhausted = asyncio.Event()

    async def update_one(self, query, update, upsert=False):
        if "heartbeat_at" in update["$set"]:
            self.heartbeat_attempts += 1
            if self.heartbeat_attempts == 4:
                self.heartbeat_exhausted.set()
            raise AutoReconnect("mongodb://user:secret@mongo/temporary")
        await super().update_one(query, update, upsert)


class ComparableBacktestsCollection:
    def __init__(self, rows, list_failures=None):
        self.rows = rows
        self.list_failures = list(list_failures or [])
        self.list_attempts = 0

    def find(self, query, _projection):
        assert query == {"backtest_id": {"$in": ["backtest-1", "backtest-2", "backtest-3"]}}
        return BacktestsCursor(self.rows, owner=self)


class SnapshotCursor:
    def __init__(self, rows):
        self.rows = rows
        self.sort_args = None

    def sort(self, field, direction):
        self.sort_args = (field, direction)
        return self

    async def to_list(self, limit):
        rows = sorted(self.rows, key=lambda row: row["rank"])
        return rows if limit is None else rows[:limit]


class FlakySnapshotCursor(SnapshotCursor):
    def __init__(self, rows, owner):
        super().__init__(rows)
        self.owner = owner

    async def to_list(self, limit):
        self.owner.attempts += 1
        if self.owner.failures:
            raise self.owner.failures.pop(0)
        return await super().to_list(limit)


class FlakySnapshotsCollection:
    def __init__(self, rows, failures=None):
        self.rows = rows
        self.failures = list(failures or [])
        self.attempts = 0

    def find(self, query, _projection):
        return FlakySnapshotCursor(
            [
                row
                for row in self.rows
                if row["experiment_id"] == query["experiment_id"]
                and row["signal_trade_date"] == query["signal_trade_date"]
            ],
            self,
        )


def test_progress_fields将日期转换为Mongo可编码字符串():
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    service._on_backtest_progress(date(2024, 1, 2), 1, 2)
    fields = service._progress_fields()

    assert fields["progress_current_date"] == "2024-01-02"
    BSON.encode(fields)


class SnapshotsCollection:
    def __init__(self, rows):
        self.rows = rows
        self.find_calls = []

    def find(self, query, projection):
        self.find_calls.append((query, projection))
        return SnapshotCursor(
            [
                row
                for row in self.rows
                if row["experiment_id"] == query["experiment_id"]
                and row["signal_trade_date"] == query["signal_trade_date"]
            ]
        )


def test_create_task_persists_queryable_queued_backtest():
    backtests = BacktestsCollection()
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "run-1",
                    "strategy_version": "strategy-v1",
                    "data_version": "data-v1",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": {
                        "initial_cash": 100_000,
                        "corporate_action_mode": "unadjusted_raw_price",
                    },
                    "start_date": "2024-01-01",
                    "end_date": "2024-12-31",
                    "frequency": "monthly",
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    task = asyncio.run(service.create_task("run-1"))

    assert task["research_run_id"] == "run-1"
    assert task["status"] == "queued"
    assert task["progress_percent"] == 0
    assert task["backtest_id"]
    assert "_id" not in task
    assert task["strategy_version"] == "strategy-v1"
    assert task["created_at"].tzinfo == timezone.utc
    assert backtests.inserted == [task]


def test_create_task_rejects_legacy_definition_that_requires_rebuild():
    """旧定义缺少新账本必需字段时，必须在创建任务前受控拒绝。"""
    backtests = BacktestsCollection()
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "legacy-run",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": {
                        "strategy_id": "strategy-v1",
                        "top_n": 30,
                    },
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    with pytest.raises(
        ValueError,
        match=(
            "^research_run_rebuild_required:missing_initial_cash,corporate_action_mode:"
            "请重建研究运行后再创建回测$"
        ),
    ):
        asyncio.run(service.create_task("legacy-run"))

    assert backtests.inserted == []


def test_create_task_rejects_legacy_run_without_definition():
    """存量研究运行缺少完整定义时，必须在创建回测前受控拒绝。"""
    backtests = BacktestsCollection()
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "legacy-run-without-definition",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    with pytest.raises(
        ValueError,
        match=(
            "^research_run_rebuild_required:missing_initial_cash,corporate_action_mode:"
            "请重建研究运行后再创建回测$"
        ),
    ):
        asyncio.run(service.create_task("legacy-run-without-definition"))

    assert backtests.inserted == []


def test_create_task_allows_total_return_definition_after_qfq_ledger_is_available():
    """总收益定义应在前复权账本可用后正常创建回测任务。"""
    backtests = BacktestsCollection()
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "legacy-total-return-run",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": {
                        "strategy_id": "strategy-v1",
                        "top_n": 10,
                        "initial_cash": 100_000,
                        "execution_rules_version": "total_return_v2",
                        "corporate_action_mode": "qfq_total_return_chain_v1",
                    },
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    task = asyncio.run(service.create_task("legacy-total-return-run"))

    assert task["definition"]["execution_rules_version"] == "total_return_v2"
    assert task["definition"]["corporate_action_mode"] == "qfq_total_return_chain_v1"
    assert backtests.inserted == [task]


def test_backtest_run_uses_experiment_definition_portfolio_parameters(monkeypatch):
    """回测若重建定义、固定持仓数或初始资金时，此测试应失败。"""
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "unadjusted_raw_price",
        "data_version": "data-v1",
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "run-1",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [{"signal_date": "2024-01-31"}],
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )
    captured = {}

    async def load_targets(experiment_id, plans, top_n):
        captured["targets"] = (experiment_id, plans, top_n)
        return {date(2024, 1, 31): ["600000"]}

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        assert require_qfq_close is False
        return [date(2024, 2, 1)], {date(2024, 2, 1): {}}, {"status": "verified"}

    class CapturingBacktestService:
        def run(self, *_args):
            captured["initial_cash"] = _args[3]
            captured["corporate_action_mode"] = _args[5]
            return {"metrics": {}}

    monkeypatch.setattr(service, "_load_targets", load_targets)
    monkeypatch.setattr(service, "_load_market_data", load_market_data)
    monkeypatch.setattr(backtest_run_module, "BacktestService", CapturingBacktestService)

    result = asyncio.run(service._run_unlocked("run-1"))

    assert captured["targets"] == ("experiment-1", [{"signal_date": "2024-01-31"}], 10)
    assert captured["initial_cash"] == 100_000
    assert captured["corporate_action_mode"] == "unadjusted_raw_price"
    assert result["definition"] == definition
    assert result["corporate_action_mode"] == "unadjusted_raw_price"
    assert result["execution_rules_version"] == "raw_open_close_v1"


def test_v3_backtest_uses_persisted_snapshots_to_build_auditable_weighted_targets(
    monkeypatch,
):
    definition = {
        "strategy_id": "a_share_defensive_multifactor_v3",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "unadjusted_raw_price",
        "data_version": "data-v1",
    }
    snapshots = SnapshotsCollection(
        [
            {
                "experiment_id": "experiment-1",
                "signal_trade_date": "2024-01-05",
                "symbol": "000001.SZ",
                "rank": 1,
                "industry": "银行",
                "factor_scores": {"volatility_60d": 0.20},
            },
            {
                "experiment_id": "experiment-1",
                "signal_trade_date": "2024-01-05",
                "symbol": "600000.SH",
                "rank": 2,
                "industry": "银行",
                "factor_scores": {"volatility_60d": 0.40},
            },
            {
                "experiment_id": "experiment-1",
                "signal_trade_date": "2024-01-12",
                "symbol": "000001.SZ",
                "rank": 11,
                "industry": "银行",
                "factor_scores": {"volatility_60d": 0.20},
            },
            {
                "experiment_id": "experiment-1",
                "signal_trade_date": "2024-01-12",
                "symbol": "600000.SH",
                "rank": 16,
                "industry": "银行",
                "factor_scores": {"volatility_60d": 0.40},
            },
            {
                "experiment_id": "experiment-1",
                "signal_trade_date": "2024-01-12",
                "symbol": "000002.SZ",
                "rank": 1,
                "industry": "银行",
                "factor_scores": {"volatility_60d": 0.25},
            },
        ]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "v3-run",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [
                        {"signal_date": "2024-01-05"},
                        {"signal_date": "2024-01-12"},
                    ],
                }
            ),
            "quant_research_factor_snapshots": snapshots,
            "quant_research_backtests": None,
        }
    )
    captured = {}

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        assert require_qfq_close is False
        return [date(2024, 1, 8)], {date(2024, 1, 8): {}}, {"status": "verified"}

    class CapturingBacktestService:
        def run(self, *_args):
            captured["targets"] = _args[1]
            return {"metrics": {}}

    monkeypatch.setattr(service, "_load_market_data", load_market_data)
    monkeypatch.setattr(backtest_run_module, "BacktestService", CapturingBacktestService)

    result = asyncio.run(service._run_unlocked("v3-run"))

    assert captured["targets"] == {
        date(2024, 1, 5): {"000001": 0.12, "600000": 0.12},
        date(2024, 1, 12): {"000001": 0.12, "000002": 0.12},
    }
    assert result["target_portfolios"] == {
        "2024-01-05": {"000001": 0.12, "600000": 0.12},
        "2024-01-12": {"000001": 0.12, "000002": 0.12},
    }
    assert result["portfolio_rules"] == {
        "max_positions": 10,
        "entry_rank": 10,
        "hold_rank": 15,
        "max_replacements": 3,
        "max_stock_weight": 0.12,
        "max_industry_weight": 0.30,
        "weighting": "inverse_volatility_60d",
    }
    assert all("factor_scores" in projection for _, projection in snapshots.find_calls)


def test_v3_backtest_rejects_invalid_persisted_snapshot():
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": SnapshotsCollection(
                [
                    {
                        "experiment_id": "experiment-1",
                        "signal_trade_date": "2024-01-05",
                        "symbol": "000001.SZ",
                        "rank": 1,
                        "industry": "银行",
                        "factor_scores": {"volatility_60d": float("nan")},
                    }
                ]
            ),
            "quant_research_backtests": None,
        }
    )

    with pytest.raises(
        ValueError,
        match="^invalid_defensive_snapshot:2024-01-05:000001:volatility_60d$",
    ):
        asyncio.run(
            service._load_defensive_targets(
                "experiment-1", [{"signal_date": "2024-01-05"}]
            )
        )


def test_v3_backtest_uses_cash_or_previous_target_for_missing_snapshots():
    """缺数日期必须保留为现金或沿用有效组合，并记录完整诊断。"""
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": SnapshotsCollection(
                [
                    {
                        "experiment_id": "experiment-1",
                        "signal_trade_date": "2021-11-12",
                        "symbol": "000001.SZ",
                        "rank": 1,
                        "industry": "银行",
                        "factor_scores": {"volatility_60d": 0.20},
                    }
                ]
            ),
            "quant_research_backtests": None,
        }
    )

    targets, _rules, data_gaps = asyncio.run(
        service._load_defensive_targets(
            "experiment-1",
            [
                {"signal_date": "2021-11-19"},
                {"signal_date": "2021-08-13"},
                {"signal_date": "2021-11-12"},
                {"signal_date": "2021-11-05"},
            ],
            [{"signal_date": "2021-08-13", "reason": "no_eligible_candidates"}],
        )
    )

    assert targets[date(2021, 8, 13)] == {}
    assert targets[date(2021, 11, 5)] == {}
    assert targets[date(2021, 11, 12)]
    assert targets[date(2021, 11, 19)] == targets[date(2021, 11, 12)]
    assert data_gaps == [
        {
            "signal_date": "2021-08-13",
            "reason": "no_eligible_candidates",
            "snapshot_exclusions": {},
            "universe_exclusions": {},
        },
        {
            "signal_date": "2021-11-05",
            "reason": "snapshot_missing",
            "snapshot_exclusions": {},
            "universe_exclusions": {},
        },
        {
            "signal_date": "2021-11-19",
            "reason": "snapshot_missing",
            "snapshot_exclusions": {},
            "universe_exclusions": {},
        },
    ]


def test_v3_backtest_rejects_duplicate_signal_dates():
    """重复信号日期必须在读取快照前被拒绝，避免覆盖统计失真。"""
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": SnapshotsCollection([]),
            "quant_research_backtests": None,
        }
    )

    with pytest.raises(ValueError, match="^duplicate_signal_date:2021-08-13$"):
        asyncio.run(
            service._load_defensive_targets(
                "experiment-1",
                [
                    {"signal_date": "2021-08-13"},
                    {"signal_date": "2021-08-13"},
                ],
            )
        )


def test_v3_backtest_result_includes_missing_snapshot_diagnostics(monkeypatch):
    """防守回测结果必须公开缺口、有效信号和覆盖率统计。"""
    definition = {
        "strategy_id": "a_share_defensive_multifactor_v3",
        "start_date": "2021-08-01",
        "end_date": "2021-11-30",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "unadjusted_raw_price",
        "data_version": "data-v1",
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "v3-gap-run",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [
                        {"signal_date": "2021-11-19"},
                        {"signal_date": "2021-08-13"},
                        {"signal_date": "2021-11-12"},
                        {"signal_date": "2021-11-05"},
                    ],
                    "data_unavailable_signal_dates": [
                        {
                            "signal_date": "2021-08-13",
                            "reason": "no_eligible_candidates",
                            "snapshot_exclusions": {"停牌": 2},
                            "universe_exclusions": {"上市天数": 1},
                        }
                    ],
                }
            ),
            "quant_research_factor_snapshots": SnapshotsCollection(
                [
                    {
                        "experiment_id": "experiment-1",
                        "signal_trade_date": "2021-11-12",
                        "symbol": "000001.SZ",
                        "rank": 1,
                        "industry": "银行",
                        "factor_scores": {"volatility_60d": 0.20},
                    }
                ]
            ),
            "quant_research_backtests": None,
        }
    )

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        assert require_qfq_close is False
        return [date(2021, 11, 15)], {date(2021, 11, 15): {}}, {"status": "verified"}

    class CapturingBacktestService:
        def run(self, *_args):
            return {"metrics": {}}

    monkeypatch.setattr(service, "_load_market_data", load_market_data)
    monkeypatch.setattr(backtest_run_module, "BacktestService", CapturingBacktestService)

    result = asyncio.run(service._run_unlocked("v3-gap-run"))

    assert result["data_gaps"][0] == {
        "signal_date": "2021-08-13",
        "reason": "no_eligible_candidates",
        "snapshot_exclusions": {"停牌": 2},
        "universe_exclusions": {"上市天数": 1},
    }
    assert result["effective_signal_dates"] == ["2021-11-12"]
    assert result["signal_date_count"] == 4
    assert result["effective_signal_count"] == 1
    assert result["data_coverage"] == 0.25
    assert result["warmup_days"] == 91


def test_v3_backtest_does_not_execute_fills_on_missing_snapshot_signal_date(monkeypatch):
    """缺口日期仅用于审计，不能作为下一交易日的实际调仓信号。"""
    definition = {
        "strategy_id": "a_share_defensive_multifactor_v3",
        "start_date": "2024-01-01",
        "end_date": "2024-01-03",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "unadjusted_raw_price",
        "data_version": "data-v1",
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "v3-gap-execution-run",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [
                        {"signal_date": "2024-01-01"},
                        {"signal_date": "2024-01-02"},
                    ],
                    "data_unavailable_signal_dates": [
                        {
                            "signal_date": "2024-01-02",
                            "reason": "no_eligible_candidates",
                        }
                    ],
                }
            ),
            "quant_research_factor_snapshots": SnapshotsCollection(
                [
                    {
                        "experiment_id": "experiment-1",
                        "signal_trade_date": "2024-01-01",
                        "symbol": "000001.SZ",
                        "rank": 1,
                        "industry": "银行",
                        "factor_scores": {"volatility_60d": 0.20},
                    }
                ]
            ),
            "quant_research_backtests": None,
        }
    )

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        assert require_qfq_close is False
        return (
            [date(2024, 1, 2), date(2024, 1, 3)],
            {
                date(2024, 1, 2): {
                    "000001": {"raw_open": 10.0, "raw_close": 10.0}
                },
                date(2024, 1, 3): {
                    "000001": {"raw_open": 20.0, "raw_close": 20.0}
                },
            },
            {"status": "verified"},
        )

    monkeypatch.setattr(service, "_load_market_data", load_market_data)

    result = asyncio.run(service._run_unlocked("v3-gap-execution-run"))

    assert result["target_portfolios"] == {
        "2024-01-01": {"000001": 0.12},
        "2024-01-02": {"000001": 0.12},
    }
    assert [
        fill for fill in result["fills"] if fill["execution_date"] == "2024-01-03"
    ] == []


def test_total_return_backtest_requires_qfq_close_and_uses_definition_versions(monkeypatch):
    """总收益口径缺少前复权收盘价必须拒绝，且结果版本须继承定义。"""
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "total_return_v2",
        "corporate_action_mode": "qfq_total_return_chain_v1",
        "data_version": "data-v1",
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "run-total-return",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [{"signal_date": "2024-01-31"}],
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )
    captured = {}

    async def load_targets(_experiment_id, _plans, _top_n):
        return {date(2024, 1, 31): ["600000"]}

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        captured["require_qfq_close"] = require_qfq_close
        return [date(2024, 2, 1)], {date(2024, 2, 1): {}}, {
            "status": "unverified",
            "reason": "missing_qfq_close",
        }

    monkeypatch.setattr(service, "_load_targets", load_targets)
    monkeypatch.setattr(service, "_load_market_data", load_market_data)

    with pytest.raises(ValueError, match="^data_version_unverified:missing_qfq_close$"):
        asyncio.run(service._run_unlocked("run-total-return"))

    assert captured["require_qfq_close"] is True


def test_total_return_backtest_persists_definition_versions_in_result(monkeypatch):
    """成功的总收益回测必须把定义中的口径原样写入结果。"""
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "total_return_v2",
        "corporate_action_mode": "qfq_total_return_chain_v1",
        "data_version": "data-v1",
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "run-total-return-success",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [{"signal_date": "2024-01-31"}],
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )
    captured = {}

    async def load_targets(_experiment_id, _plans, _top_n):
        return {date(2024, 1, 31): ["600000"]}

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        captured["require_qfq_close"] = require_qfq_close
        return [date(2024, 2, 1)], {date(2024, 2, 1): {}}, {"status": "verified"}

    class CapturingBacktestService:
        def run(self, *_args):
            captured["corporate_action_mode"] = _args[5]
            return {"metrics": {}}

    monkeypatch.setattr(service, "_load_targets", load_targets)
    monkeypatch.setattr(service, "_load_market_data", load_market_data)
    monkeypatch.setattr(backtest_run_module, "BacktestService", CapturingBacktestService)

    result = asyncio.run(service._run_unlocked("run-total-return-success"))

    assert captured == {
        "require_qfq_close": True,
        "corporate_action_mode": "qfq_total_return_chain_v1",
    }
    assert result["backtest_id"] == "experiment-1:total_return_v2"
    assert result["corporate_action_mode"] == "qfq_total_return_chain_v1"
    assert result["execution_rules_version"] == "total_return_v2"
    assert result["warning"] == "公司行动按前复权总收益链计量，不提供逐笔分红流水。"


def test_risk_enabled_total_return_backtest_loads_verified_benchmark_and_persists_version(monkeypatch):
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-01-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "total_return_v2",
        "corporate_action_mode": "qfq_total_return_chain_v1",
        "data_version": "data-v1",
        "risk_config": {"enabled": True, "target_volatility": 0.08},
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "risk-run",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [{"signal_date": "2024-01-01"}],
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )
    captured = {}

    async def load_targets(_experiment_id, _plans, _top_n):
        return {date(2024, 1, 1): ["000001"]}

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        assert require_qfq_close is True
        return [date(2024, 1, 2)], {date(2024, 1, 2): {}}, {"status": "verified"}

    class FakeBenchmarkIndexService:
        def __init__(self, _database):
            pass

        async def load_verified(self, start_date, end_date, index_code="000300.SH"):
            captured["benchmark_request"] = (start_date, end_date, index_code)
            return [{"trade_date": "2024-01-02", "close": 3500.0, "index_code": index_code}]

    class CapturingBacktestService:
        def run(self, *_args, **kwargs):
            captured["benchmark_by_date"] = kwargs["benchmark_by_date"]
            captured["risk_config"] = kwargs["risk_config"]
            return {"metrics": {}}

    monkeypatch.setattr(service, "_load_targets", load_targets)
    monkeypatch.setattr(service, "_load_market_data", load_market_data)
    monkeypatch.setattr(backtest_run_module, "BenchmarkIndexService", FakeBenchmarkIndexService)
    monkeypatch.setattr(backtest_run_module, "BacktestService", CapturingBacktestService)

    result = asyncio.run(service._run_unlocked("risk-run"))

    assert captured["benchmark_request"] == (date(2024, 1, 2), date(2024, 1, 2), "000300.SH")
    assert captured["benchmark_by_date"] == {date(2024, 1, 2): {"close": 3500.0}}
    assert captured["risk_config"] == definition["risk_config"]
    assert result["benchmark_version"]["record_count"] == 1
    assert result["definition"]["benchmark_version"] == result["benchmark_version"]


def test_risk_enabled_total_return_backtest_rejects_incomplete_benchmark(monkeypatch):
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-01-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "total_return_v2",
        "corporate_action_mode": "qfq_total_return_chain_v1",
        "data_version": "data-v1",
        "risk_config": {"enabled": True},
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "risk-run-incomplete",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [{"signal_date": "2024-01-01"}],
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    async def load_targets(_experiment_id, _plans, _top_n):
        return {date(2024, 1, 1): ["000001"]}

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        return [date(2024, 1, 2)], {date(2024, 1, 2): {}}, {"status": "verified"}

    class FakeBenchmarkIndexService:
        def __init__(self, _database):
            pass

        async def load_verified(self, *_args, **_kwargs):
            raise ValueError("benchmark_data_incomplete:000300.SH")

    monkeypatch.setattr(service, "_load_targets", load_targets)
    monkeypatch.setattr(service, "_load_market_data", load_market_data)
    monkeypatch.setattr(backtest_run_module, "BenchmarkIndexService", FakeBenchmarkIndexService)

    with pytest.raises(ValueError, match="^benchmark_data_incomplete:000300.SH$"):
        asyncio.run(service._run_unlocked("risk-run-incomplete"))


def test_legacy_raw_backtest_runs_without_qfq_close(monkeypatch):
    """存量原始价格定义不得被默认前复权账本阻断。"""
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 2,
        "initial_cash": 20_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "unadjusted_raw_price",
        "data_version": "data-v1",
    }
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "legacy-raw-run",
                    "experiment_id": "experiment-1",
                    "definition_hash": "definition-1",
                    "definition": definition,
                    "plans": [{"signal_date": "2024-01-31"}],
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    async def load_targets(_experiment_id, _plans, _top_n):
        return {date(2024, 1, 31): ["000001", "600000"]}

    async def load_market_data(_start_date, _end_date, require_qfq_close=False):
        assert require_qfq_close is False
        return [date(2024, 2, 1)], {
            date(2024, 2, 1): {
                "000001": {"raw_open": 10, "raw_close": 10},
                "600000": {"raw_open": 10, "raw_close": 10},
            }
        }, {"status": "verified"}

    monkeypatch.setattr(service, "_load_targets", load_targets)
    monkeypatch.setattr(service, "_load_market_data", load_market_data)

    result = asyncio.run(service._run_unlocked("legacy-raw-run"))

    assert result["fills"]
    assert result["equity_curve"]
    assert result["corporate_action_mode"] == "unadjusted_raw_price"


def test_load_market_data_projects_qfq_close_for_total_return_definitions():
    """总收益账本读取行情时必须投影并保留前复权收盘价。"""
    cursor = CursorThatRequiresBatchIteration(
        [{
            "trade_date": "2024-01-02",
            "code": "600000.SH",
            "raw_open": 10,
            "raw_close": 10.5,
            "qfq_close": 11.5,
            "updated_at": "2024-02-01T00:00:00+00:00",
        }]
    )
    quotes = QuotesCollection(cursor)
    service = BacktestRunService(
        {
            "stock_daily_quotes": quotes,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    _days, prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31), True)
    )

    assert prices[date(2024, 1, 2)]["600000"]["qfq_close"] == 11.5
    assert version["status"] == "verified"
    assert quotes.find_args[1]["qfq_close"] == 1


def test_load_market_data_rejects_missing_qfq_close_when_total_return_is_required():
    """总收益定义不能用缺失前复权收盘价的行情启动。"""
    cursor = CursorThatRequiresBatchIteration(
        [{
            "trade_date": "2024-01-02",
            "code": "600000.SH",
            "raw_open": 10,
            "raw_close": 10.5,
            "updated_at": "2024-02-01T00:00:00+00:00",
        }]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": QuotesCollection(cursor),
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    days, prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31), True)
    )

    assert days == []
    assert prices == {}
    assert version["reason"] == "missing_qfq_close"


@pytest.mark.parametrize("qfq_close", [float("nan"), float("inf"), float("-inf")])
def test_load_market_data_rejects_non_finite_qfq_close_when_total_return_is_required(
    qfq_close,
):
    """非有限前复权收盘价不得被当作总收益链的有效行情。"""
    cursor = CursorThatRequiresBatchIteration(
        [{
            "trade_date": "2024-01-02",
            "code": "600000.SH",
            "raw_open": 10,
            "raw_close": 10.5,
            "qfq_close": qfq_close,
            "updated_at": "2024-02-01T00:00:00+00:00",
        }]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": QuotesCollection(cursor),
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    days, prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31), True)
    )

    assert days == []
    assert prices == {}
    assert version["reason"] == "missing_qfq_close"


@pytest.mark.parametrize(
    "field, third_value",
    [
        ("top_n", 20),
        ("initial_cash", 200_000),
        ("corporate_action_mode", "qfq_total_return_chain_v1"),
    ],
)
def test_compare_rejects_non_comparable_third_backtest(field, third_value):
    """第三项绕过完整实验定义校验时，此回归测试必须失败。"""
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "unadjusted_raw_price",
        "data_version": "data-v1",
    }
    rows = [
        {"backtest_id": "backtest-1", "definition": definition, "market_data_version": {"version": "v1"}},
        {"backtest_id": "backtest-2", "definition": definition, "market_data_version": {"version": "v1"}},
        {
            "backtest_id": "backtest-3",
            "definition": {**definition, field: third_value},
            "market_data_version": {"version": "v1"},
        },
    ]
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": ComparableBacktestsCollection(rows),
        }
    )

    with pytest.raises(ValueError, match=f"^experiments_not_comparable:{field}$"):
        asyncio.run(service.compare(["backtest-1", "backtest-2", "backtest-3"]))


def test_compare在连接失败后重试并返回可比较结果():
    """compare 的游标读取绕过统一重试时，此测试必须失败。"""
    definition = {
        "strategy_id": "strategy-v1",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "frequency": "weekly",
        "top_n": 10,
        "initial_cash": 100_000,
        "universe_mode": "transitional",
        "execution_rules_version": "raw_open_close_v1",
        "corporate_action_mode": "unadjusted_raw_price",
        "data_version": "data-v1",
    }
    rows = [
        {
            "backtest_id": backtest_id,
            "definition": definition,
            "market_data_version": {"version": "v1"},
        }
        for backtest_id in ("backtest-1", "backtest-2", "backtest-3")
    ]
    backtests = ComparableBacktestsCollection(
        rows,
        list_failures=[ServerSelectionTimeoutError("temporary compare failure")],
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        mongo_retry_backoff_seconds=0,
    )

    result = asyncio.run(
        service.compare(["backtest-1", "backtest-2", "backtest-3"])
    )

    assert [item["backtest_id"] for item in result] == [
        "backtest-1",
        "backtest-2",
        "backtest-3",
    ]
    assert backtests.list_attempts == 2


def test_create_task_rejects_an_existing_active_task():
    backtests = ActiveTaskConstrainedBacktestsCollection(
        [{"backtest_id": "active", "research_run_id": "run-1", "status": "queued"}]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "run-1",
                    "definition": {
                        "initial_cash": 100_000,
                        "corporate_action_mode": "unadjusted_raw_price",
                    },
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    with pytest.raises(BacktestTaskAlreadyActiveError):
        asyncio.run(service.create_task("run-1"))


def test_create_task_allows_only_one_concurrent_active_task():
    backtests = ActiveTaskConstrainedBacktestsCollection()
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": RunsCollection(
                {
                    "run_id": "run-1",
                    "definition": {
                        "initial_cash": 100_000,
                        "corporate_action_mode": "unadjusted_raw_price",
                    },
                }
            ),
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    async def create_twice():
        return await asyncio.gather(
            service.create_task("run-1"),
            service.create_task("run-1"),
            return_exceptions=True,
        )

    results = asyncio.run(create_twice())

    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, BacktestTaskAlreadyActiveError) for result in results) == 1
    assert len(backtests.inserted) == 1


def test_create_task先回收并重试研究查询和任务插入():
    """入口漏掉回收或任一 Mongo 操作未重试时，此测试必须失败。"""
    events = []
    runs = RunsCollection(
        {
            "run_id": "run-1",
            "definition": {
                "initial_cash": 100_000,
                "corporate_action_mode": "unadjusted_raw_price",
            },
        },
        failures=[ServerSelectionTimeoutError("temporary run lookup failure")],
        events=events,
    )
    backtests = BacktestsCollection(
        insert_failures=[AutoReconnect("temporary insert failure")],
        events=events,
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": runs,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        mongo_retry_backoff_seconds=0,
    )

    task = asyncio.run(service.create_task("run-1"))

    assert task["status"] == "queued"
    assert runs.find_attempts == 2
    assert backtests.insert_attempts == 2
    assert events[0] == "run_find"
    assert events.index("run_find") < events.index("insert")


def test_list_for_research_run_returns_newest_task_first():
    backtests = BacktestsCollection(
        [
            {"backtest_id": "newest", "created_at": datetime(2024, 1, 2, tzinfo=timezone.utc)},
            {"backtest_id": "oldest", "created_at": datetime(2024, 1, 1, tzinfo=timezone.utc)},
        ]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    tasks = asyncio.run(service.list_for_research_run("run-1"))

    assert [task["backtest_id"] for task in tasks] == ["newest", "oldest"]
    assert backtests.cursor.sort_args == ("created_at", -1)


def test_list_for_research_run不在轮询请求中执行僵尸回收():
    backtests = BacktestsCollection(
        [{"backtest_id": "backtest-1", "research_run_id": "run-1"}]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    async def unexpected_recovery(*_args, **_kwargs):
        raise AssertionError("列表轮询不应等待僵尸任务回收")

    service.recover_stale_backtests = unexpected_recovery

    tasks = asyncio.run(service.list_for_research_run("run-1"))

    assert [task["backtest_id"] for task in tasks] == ["backtest-1"]


def test_load_targets按单个信号日重试Mongo读取():
    snapshots = FlakySnapshotsCollection(
        [
            {
                "experiment_id": "experiment-1",
                "signal_trade_date": "2024-01-01",
                "symbol": "000001.SZ",
                "rank": 1,
            },
            {
                "experiment_id": "experiment-1",
                "signal_trade_date": "2024-01-08",
                "symbol": "000002.SZ",
                "rank": 1,
            },
        ],
        failures=[AutoReconnect("temporary snapshot failure")],
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": snapshots,
            "quant_research_backtests": None,
        },
        mongo_retry_backoff_seconds=0,
    )

    targets = asyncio.run(
        service._load_targets(
            "experiment-1",
            [{"signal_date": "2024-01-01"}, {"signal_date": "2024-01-08"}],
            1,
        )
    )

    assert targets == {
        date(2024, 1, 1): ["000001"],
        date(2024, 1, 8): ["000002"],
    }
    assert snapshots.attempts == 3


def test_list_for_research_run先回收并重试查询():
    """列表入口未先回收或游标读取未重试时，此测试必须失败。"""
    events = []
    backtests = BacktestsCollection(
        [{"backtest_id": "backtest-1", "research_run_id": "run-1"}],
        list_failures=[AutoReconnect("temporary list failure")],
        events=events,
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        mongo_retry_backoff_seconds=0,
    )

    tasks = asyncio.run(service.list_for_research_run("run-1"))

    assert [task["backtest_id"] for task in tasks] == ["backtest-1"]
    assert backtests.list_attempts == 2
    assert events[0] == "list_find"


def test_get在连接失败后重试并返回任务():
    """get 绕过统一重试时，首次连接失败会直接泄漏。"""
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1"},
        find_failures=[ServerSelectionTimeoutError("temporary get failure")],
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        mongo_retry_backoff_seconds=0,
    )

    task = asyncio.run(service.get("backtest-1"))

    assert task["research_run_id"] == "run-1"
    assert backtests.find_attempts == 2


def test_execute_marks_task_running_then_succeeded_and_persists_result(monkeypatch):
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        redis_service=LockingRedisService("lock-token"),
    )

    async def completed_backtest(_research_run_id):
        return {
            "backtest_id": "legacy-result-id",
            "metrics": {"fill_count": 2},
            "equity_curve": [{"date": "2024-01-02", "equity": 100_000.0}],
            "fills": [{"symbol": "600000"}],
            "rejections": [],
            "cash": 10.0,
            "positions": {},
            "market_data_version": {"status": "verified"},
            "warning": "不含公司行动调整",
            "corporate_action_adjustments": [
                {"code": "600000", "adjustment": 12.34}
            ],
            "data_gaps": [{"signal_date": "2021-08-13", "reason": "snapshot_missing"}],
            "effective_signal_dates": ["2021-11-12"],
            "signal_date_count": 4,
            "effective_signal_count": 1,
            "data_coverage": 0.25,
            "warmup_days": 91,
        }

    monkeypatch.setattr(service, "_run_unlocked", completed_backtest)

    asyncio.run(service.execute("backtest-1"))

    assert backtests.updates[0]["$set"] == {
        "status": "running",
        "stage": "loading_market_data",
        "progress_percent": 5,
        "started_at": backtests.updates[0]["$set"]["started_at"],
        "error_summary": None,
    }
    assert backtests.updates[-1]["$set"]["status"] == "succeeded"
    assert backtests.updates[-1]["$set"]["stage"] == "completed"
    assert backtests.updates[-1]["$set"]["progress_percent"] == 100
    assert backtests.updates[-1]["$set"]["metrics"]["fill_count"] == 2
    assert backtests.updates[-1]["$set"]["corporate_action_adjustments"] == [
        {"code": "600000", "adjustment": 12.34}
    ]
    assert backtests.updates[-1]["$set"]["data_gaps"] == [
        {"signal_date": "2021-08-13", "reason": "snapshot_missing"}
    ]
    assert backtests.updates[-1]["$set"]["effective_signal_dates"] == ["2021-11-12"]
    assert backtests.updates[-1]["$set"]["signal_date_count"] == 4
    assert backtests.updates[-1]["$set"]["effective_signal_count"] == 1
    assert backtests.updates[-1]["$set"]["data_coverage"] == 0.25
    assert backtests.updates[-1]["$set"]["warmup_days"] == 91
    assert backtests.updates[-1]["$set"]["finished_at"].tzinfo == timezone.utc
    assert backtests.task["backtest_id"] == "backtest-1"


def test_execute_marks_task_failed_with_error_summary(monkeypatch):
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        redis_service=LockingRedisService("lock-token"),
    )

    async def failed_backtest(_research_run_id):
        raise ValueError("missing_or_invalid_raw_open")

    monkeypatch.setattr(service, "_run_unlocked", failed_backtest)

    asyncio.run(service.execute("backtest-1"))

    assert backtests.updates[-1]["$set"]["status"] == "failed"
    assert backtests.updates[-1]["$set"]["stage"] == "failed"
    assert "missing_or_invalid_raw_open" in backtests.updates[-1]["$set"]["error_summary"]
    assert backtests.updates[-1]["$set"]["finished_at"].tzinfo == timezone.utc


def test_execute_marks_task_failed_when_redis_lock_is_already_held():
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    redis_service = LockingRedisService(None)
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        redis_service=redis_service,
    )

    asyncio.run(service.execute("backtest-1"))

    assert backtests.updates[-1]["$set"]["status"] == "failed"
    assert backtests.updates[-1]["$set"]["stage"] == "failed"
    assert "BacktestAlreadyRunningError" in backtests.updates[-1]["$set"]["error_summary"]
    assert backtests.updates[-1]["$set"]["finished_at"].tzinfo == timezone.utc
    assert redis_service.release_calls == []


def test_execute在状态回写第一次连接失败后重试并最终失败(monkeypatch):
    """状态更新缺少连接重试时，此测试必须阻止计算被跳过。"""
    monkeypatch.setattr(
        backtest_run_module,
        "settings",
        type(
            "TestSettings",
            (),
            {
                "MONGO_RETRY_ATTEMPTS": 4,
                "MONGO_RETRY_BACKOFF_SECONDS": 0,
                "BACKTEST_STALE_TIMEOUT_SECONDS": 3600,
                "BACKTEST_HEARTBEAT_INTERVAL_SECONDS": 30,
            },
        )(),
        raising=False,
    )
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"},
        update_failures=[ServerSelectionTimeoutError("temporary dns failure")],
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        redis_service=LockingRedisService("lock-token"),
    )
    run_calls = 0

    async def failed_backtest(_research_run_id):
        nonlocal run_calls
        run_calls += 1
        raise ValueError("invalid_backtest_definition")

    monkeypatch.setattr(service, "_run_unlocked", failed_backtest)

    asyncio.run(service.execute("backtest-1"))

    assert run_calls == 1
    assert backtests.update_attempts >= 4
    assert backtests.task["status"] == "failed"
    assert "ValueError" in backtests.task["error_summary"]


def test_execute不会重试整段回测而是保留失败状态(monkeypatch):
    """整段回测不再从头重跑，Mongo重试由各个读取操作负责。"""
    monkeypatch.setattr(
        backtest_run_module,
        "settings",
        type(
            "TestSettings",
            (),
            {
                "MONGO_RETRY_ATTEMPTS": 4,
                "MONGO_RETRY_BACKOFF_SECONDS": 0,
                "BACKTEST_STALE_TIMEOUT_SECONDS": 3600,
                "BACKTEST_HEARTBEAT_INTERVAL_SECONDS": 30,
            },
        )(),
        raising=False,
    )
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        redis_service=LockingRedisService("lock-token"),
    )
    run_calls = 0

    async def eventually_completed_backtest(_research_run_id):
        nonlocal run_calls
        run_calls += 1
        if run_calls == 1:
            raise AutoReconnect("temporary disconnect")
        return {"metrics": {"fill_count": 0}}

    monkeypatch.setattr(service, "_run_unlocked", eventually_completed_backtest)

    asyncio.run(service.execute("backtest-1"))

    assert run_calls == 1
    assert backtests.task["status"] == "failed"
    assert "AutoReconnect" in backtests.task["error_summary"]


def test_execute启动心跳并在释放锁前取消等待():
    """心跳未启动或锁在心跳停止前释放时，此测试必须失败。"""
    backtests = ExecutableBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    redis_service = LockingRedisService("lock-token")
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        redis_service=redis_service,
        mongo_retry_backoff_seconds=0,
        heartbeat_interval_seconds=0,
    )

    async def completed_after_heartbeat_started(_research_run_id):
        for _ in range(10):
            if backtests.heartbeat_seen.is_set():
                break
            await asyncio.sleep(0)
        return {"metrics": {"fill_count": 0}}

    service._run_unlocked = completed_after_heartbeat_started

    asyncio.run(service.execute("backtest-1"))

    heartbeat_updates = [
        update["$set"] for update in backtests.updates if "heartbeat_at" in update["$set"]
    ]
    assert heartbeat_updates
    assert heartbeat_updates[-1]["heartbeat_at"].tzinfo == timezone.utc
    assert redis_service.pending_tasks_at_release == []


def test_execute心跳连接失败只记录安全日志且主回测成功(caplog):
    """心跳异常传播、取消主任务或泄露 URI 凭据时，此测试必须失败。"""
    backtests = HeartbeatFailingBacktestsCollection(
        {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        },
        redis_service=LockingRedisService("lock-token"),
        mongo_retry_backoff_seconds=0,
        heartbeat_interval_seconds=0,
    )

    async def completed_after_heartbeat_failure(_research_run_id):
        for _ in range(20):
            if backtests.heartbeat_exhausted.is_set():
                break
            await asyncio.sleep(0)
        return {"metrics": {"fill_count": 0}}

    service._run_unlocked = completed_after_heartbeat_failure

    with caplog.at_level("ERROR"):
        asyncio.run(service.execute("backtest-1"))

    assert backtests.heartbeat_attempts == 4
    assert backtests.task["status"] == "succeeded"
    assert "回测心跳更新失败" in caplog.text
    assert "backtest-1" in caplog.text
    assert "AutoReconnect" in caplog.text
    assert "secret" not in caplog.text


def test_recover_stale_backtests只回收超时运行记录():
    """回收条件过宽或忽略心跳时，此测试必须暴露误回收。"""
    now = datetime(2026, 8, 14, 8, 0, tzinfo=timezone.utc)
    backtests = BacktestsCollection(
        [
            {
                "backtest_id": "stale-running",
                "status": "running",
                "started_at": now - timedelta(hours=3),
                "heartbeat_at": now - timedelta(hours=2),
                "finished_at": None,
            },
            {
                "backtest_id": "active-running",
                "status": "running",
                "started_at": now - timedelta(hours=2),
                "heartbeat_at": now,
                "finished_at": None,
            },
            {
                "backtest_id": "queued",
                "status": "queued",
                "started_at": now - timedelta(hours=2),
                "heartbeat_at": now - timedelta(hours=2),
                "finished_at": None,
            },
        ]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    asyncio.run(service.recover_stale_backtests(now))

    assert backtests.by_id["stale-running"]["status"] == "failed"
    assert backtests.by_id["stale-running"]["stage"] == "failed"
    assert (
        backtests.by_id["stale-running"]["error_summary"]
        == "stale_backtest_recovered"
    )
    assert backtests.by_id["stale-running"]["finished_at"] == now
    assert backtests.by_id["active-running"]["status"] == "running"
    assert backtests.by_id["queued"]["status"] == "queued"


def test_旧记录缺少heartbeat时使用started_at回收():
    """旧记录没有 heartbeat_at 时，超时 started_at 必须仍可被回收。"""
    now = datetime(2026, 8, 14, 8, 0, tzinfo=timezone.utc)
    backtests = BacktestsCollection(
        [
            {
                "backtest_id": "legacy-stale-running",
                "status": "running",
                "started_at": now - timedelta(hours=2),
                "finished_at": None,
            }
        ]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": backtests,
        }
    )

    asyncio.run(service.recover_stale_backtests(now))

    assert backtests.by_id["legacy-stale-running"]["status"] == "failed"
    assert (
        backtests.by_id["legacy-stale-running"]["error_summary"]
        == "stale_backtest_recovered"
    )


def test_stale_recovery_loop启动立即回收并支持停止():
    """后台回收器必须启动即检查，收到停止信号后不能继续轮询。"""
    stop_event = asyncio.Event()
    calls = []
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    async def recover_once():
        calls.append("recover")
        stop_event.set()

    service.recover_stale_backtests = recover_once

    asyncio.run(
        service.run_stale_recovery_loop(
            stop_event,
            interval_seconds=60,
        )
    )

    assert calls == ["recover"]


def test_stale_recovery_loop单周期失败后继续重试并记录日志(caplog):
    """Mongo瞬断不能终止后台回收器，下一周期仍必须执行回收。"""
    stop_event = asyncio.Event()
    calls = []
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    async def recover_after_transient_failure():
        calls.append("recover")
        if len(calls) == 1:
            raise AutoReconnect("temporary mongodb outage")
        stop_event.set()

    service.recover_stale_backtests = recover_after_transient_failure

    with caplog.at_level("ERROR"):
        asyncio.run(
            service.run_stale_recovery_loop(
                stop_event,
                interval_seconds=0.001,
            )
        )

    assert calls == ["recover", "recover"]
    assert "后台回收超时回测失败" in caplog.text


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


def test_load_market_data_reports_missing_updated_at_reason():
    cursor = CursorThatRequiresBatchIteration(
        [{
            "trade_date": "2024-01-02",
            "code": "600000.SH",
            "raw_open": 10,
            "raw_close": 10.5,
        }]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": QuotesCollection(cursor),
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    _trading_days, _prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31))
    )

    assert version == {
        "status": "unverified",
        "reason": "missing_updated_at",
        "source": "tushare",
        "covered_start": "2024-01-01",
        "covered_end": "2024-01-31",
    }


def test_load_market_data_uses_object_id_time_for_legacy_rows():
    cursor = CursorThatRequiresBatchIteration(
        [{
            "_id": ObjectId.from_datetime(datetime(2024, 2, 1, tzinfo=timezone.utc)),
            "trade_date": "2024-01-02",
            "code": "600000.SH",
            "raw_open": 10,
            "raw_close": 10.5,
        }]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": QuotesCollection(cursor),
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    _trading_days, _prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31))
    )

    assert version["status"] == "verified"
    assert version["maximum_updated_at"] == "2024-02-01 00:00:00+00:00"


def test_load_market_data_reports_no_market_data_reason():
    service = BacktestRunService(
        {
            "stock_daily_quotes": QuotesCollection(CursorThatRequiresBatchIteration([])),
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    _trading_days, _prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31))
    )

    assert version == {
        "status": "unverified",
        "reason": "no_market_data",
        "source": "tushare",
        "covered_start": "2024-01-01",
        "covered_end": "2024-01-31",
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


def test_backtest_run不会重试整段计算(monkeypatch):
    """直接 run 路径也不从头重跑，避免长任务重复计算。"""
    redis_service = LockingRedisService("lock-token")
    service = BacktestRunService(
        {
            "stock_daily_quotes": None,
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        },
        redis_service=redis_service,
        mongo_retry_backoff_seconds=0,
    )
    run_attempts = 0

    async def eventually_completed(_research_run_id):
        nonlocal run_attempts
        run_attempts += 1
        if run_attempts == 1:
            raise AutoReconnect("temporary run failure")
        return {"metrics": {"fill_count": 0}}

    monkeypatch.setattr(service, "_run_unlocked", eventually_completed)

    with pytest.raises(AutoReconnect):
        asyncio.run(service.run("run-1"))

    assert run_attempts == 1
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
    from app.routers.quant_research import BacktestRunRequest, create_backtest

    class FakeBacktestService:
        async def create_task(self, _research_run_id):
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
    assert error.value.detail["research_run_id"] == "run-1"


def test_serialize_dates_makes_backtest_result_mongo_safe():
    result = BacktestRunService._serialize_dates({
        "equity_curve": [{"trade_date": date(2022, 4, 29), "equity": 100.0}],
        "fills": [{"execution_date": date(2022, 4, 29)}],
        "nested": (datetime(2022, 4, 29, tzinfo=timezone.utc),),
    })

    assert result == {
        "equity_curve": [{"trade_date": "2022-04-29", "equity": 100.0}],
        "fills": [{"execution_date": "2022-04-29"}],
        "nested": ["2022-04-29T00:00:00+00:00"],
    }
