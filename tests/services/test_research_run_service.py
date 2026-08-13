import asyncio
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from bson import BSON
import pytest

from app.models.quant_research import ResearchRunRequest, ResearchRunStatus
from app.services.quant_research.research_calendar_service import RebalancePlan
from app.services.quant_research.research_run_service import (
    ResearchRunService,
    ResearchRunRecord,
    _MongoResearchRunRepository,
    execute_research_run,
)


class FakeCalendarService:
    def __init__(self, plans):
        self.plans = plans

    def plan_rebalances(self, start_date, end_date, frequency):
        return list(self.plans)


class FakeRepository:
    def __init__(self):
        self.runs = {}
        self.snapshots = []
        self.update_history = []
        self.cancel_after_snapshot_writes = None
        self.cancel_during_finalize = False
        self.snapshot_writes = 0

    async def create_run(self, run):
        document = dict(run)
        self.runs[document["run_id"]] = deepcopy(document)
        return document["run_id"]

    async def update_run(self, run_id, updates):
        terminal_statuses = {
            ResearchRunStatus.SUCCEEDED,
            ResearchRunStatus.PARTIAL_SUCCESS,
            ResearchRunStatus.FAILED,
        }
        if (
            self.cancel_during_finalize
            and updates.get("status") in terminal_statuses
            and "finished_at" in updates
        ):
            self._inject_finalize_cancel(run_id)
        self.runs[run_id].update(deepcopy(dict(updates)))
        self.update_history.append((run_id, deepcopy(dict(updates))))
        return True

    async def get_run(self, run_id):
        run = self.runs.get(run_id)
        return deepcopy(run) if run is not None else None

    async def list_runs(self):
        return [deepcopy(run) for run in self.runs.values()]

    async def upsert_snapshots(self, snapshots):
        self.snapshots.extend(deepcopy(list(snapshots)))
        self.snapshot_writes += 1
        if self.snapshot_writes == self.cancel_after_snapshot_writes:
            next(iter(self.runs.values()))["cancel_requested"] = True
        return len(snapshots)

    async def update_run_if_not_cancelled(self, run_id, updates):
        if self.cancel_during_finalize:
            self._inject_finalize_cancel(run_id)
        if self.runs[run_id].get("cancel_requested"):
            return False
        return await self.update_run(run_id, updates)

    def _inject_finalize_cancel(self, run_id):
        self.cancel_during_finalize = False
        self.runs[run_id].update(
            {
                "cancel_requested": True,
                "status": ResearchRunStatus.CANCELLED,
            }
        )


class BsonCheckingCollection:
    def __init__(self):
        self.inserted = []
        self.updated = []
        self.documents = []

    async def insert_one(self, document):
        BSON.encode(document)
        self.inserted.append(deepcopy(document))
        self.documents.append(deepcopy(document))
        return SimpleNamespace()

    async def update_one(self, query, update, upsert=False):
        BSON.encode(query)
        BSON.encode(update)
        self.updated.append((deepcopy(query), deepcopy(update), upsert))
        for document in self.documents:
            if self._matches(document, query):
                document.update(deepcopy(update["$set"]))
                return SimpleNamespace(matched_count=1)
        if upsert:
            self.documents.append({**deepcopy(query), **deepcopy(update["$set"])})
            return SimpleNamespace(matched_count=0)
        return SimpleNamespace(matched_count=0)

    async def distinct(self, field, query):
        return list(
            {
                document[field]
                for document in self.documents
                if self._matches(document, query)
            }
        )

    def find(self, query, projection=None):
        return BsonCheckingCursor(
            [
                deepcopy(document)
                for document in self.documents
                if self._matches(document, query)
            ]
        )

    @staticmethod
    def _matches(document, query):
        for key, expected in query.items():
            if isinstance(expected, dict) and "$ne" in expected:
                if document.get(key) == expected["$ne"]:
                    return False
            elif document.get(key) != expected:
                return False
        return True


class BsonCheckingCursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, field, direction):
        self.documents.sort(
            key=lambda document: document[field], reverse=direction < 0
        )
        return self

    async def to_list(self, length=None):
        return self.documents if length is None else self.documents[:length]


class BsonCheckingDatabase(dict):
    def __missing__(self, key):
        collection = BsonCheckingCollection()
        self[key] = collection
        return collection


class FakeSnapshotService:
    def __init__(self, failing_dates=None):
        self.failing_dates = set(failing_dates or ())
        self.loaded_dates = []

    async def load_snapshot(self, signal_date):
        self.loaded_dates.append(signal_date)
        if signal_date in self.failing_dates:
            raise RuntimeError(f"{signal_date.isoformat()} 数据缺失")
        return (
            [
                {
                    "code": "600000",
                    "name": "浦发银行",
                    "list_date": "1999-11-10",
                    "industry": "银行",
                    "volatility_60d": 0.12,
                    "suspended": False,
                }
            ],
            {"missing_required_data": 2} if signal_date == date(2024, 1, 31) else {},
        )


class FakeUniverseService:
    def build(self, securities, signal_date):
        return list(securities), {"listing_age": 1} if signal_date == date(2024, 1, 31) else {}


class EmptyScoringService:
    def __init__(self):
        self.calls = 0

    def score_snapshot(self, securities):
        self.calls += 1
        return [] if self.calls == 1 else FakeScoringService().score_snapshot(securities)


class AllEmptyScoringService:
    def score_snapshot(self, securities):
        return []


class FakeScoringService:
    def score_snapshot(self, securities):
        return [
            {
                **security,
                "rank": 1,
                "universe_mode": "transitional",
                "quality_score": 80.0,
                "value_score": 70.0,
                "momentum_score": 60.0,
                "robust_trend_score": 60.0,
                "low_volatility_score": 90.0,
                "composite_score": 70.0,
            }
            for security in securities
        ]


class FakeSchedulerService:
    def __init__(self):
        self.jobs = []

    def add_job(self, function, trigger, **kwargs):
        self.jobs.append((function, trigger, kwargs))


def make_request():
    return ResearchRunRequest(
        start_date=date(2024, 1, 1),
        end_date=date(2024, 2, 29),
    )


def make_plans():
    return [
        RebalancePlan(date(2024, 1, 31), date(2024, 2, 1)),
        RebalancePlan(date(2024, 2, 29), date(2024, 3, 1)),
    ]


def make_service(*, now=None, failing_dates=None):
    repository = FakeRepository()
    snapshot_service = FakeSnapshotService(failing_dates)
    scheduler_service = FakeSchedulerService()
    service = ResearchRunService(
        calendar_service=FakeCalendarService(make_plans()),
        repository=repository,
        snapshot_service=snapshot_service,
        universe_service=FakeUniverseService(),
        scoring_service=FakeScoringService(),
        scheduler_service=scheduler_service,
        now=(lambda: now) if now is not None else None,
        run_id_factory=lambda: "run-001",
    )
    return service, repository, snapshot_service, scheduler_service


def test_空评分日期记录数据缺口诊断并返回部分成功():
    async def scenario():
        repository = FakeRepository()
        snapshot_service = FakeSnapshotService()
        scheduler_service = FakeSchedulerService()
        service = ResearchRunService(
            calendar_service=FakeCalendarService(make_plans()),
            repository=repository,
            snapshot_service=snapshot_service,
            universe_service=FakeUniverseService(),
            scoring_service=EmptyScoringService(),
            scheduler_service=scheduler_service,
            run_id_factory=lambda: "run-001",
        )
        run = await service.submit(make_request())

        await service.execute(run.run_id)

        result = await service.get(run.run_id)
        assert result.status.value == "partial_success"
        assert result.data_unavailable_signal_dates == [
            {
                "signal_date": "2024-01-31",
                "reason": "no_eligible_candidates",
                "snapshot_exclusions": {"missing_required_data": 2},
                "universe_exclusions": {"listing_age": 1},
            }
        ]
        assert result.checkpoints["2024-01-31"] == {
            "status": "data_unavailable",
            "reason": "no_eligible_candidates",
            "snapshot_exclusions": {"missing_required_data": 2},
            "universe_exclusions": {"listing_age": 1},
        }
        assert result.checkpoints["2024-02-29"]["status"] == "completed"

    asyncio.run(scenario())


def test_旧研究运行文档缺少数据缺口字段时使用空列表默认值():
    result = ResearchRunRecord(
        {
            "run_id": "run-old",
            "status": "succeeded",
        }
    )

    assert result.data_unavailable_signal_dates == []


def test_所有信号日期均数据缺口时返回部分成功并保留完整诊断():
    async def scenario():
        repository = FakeRepository()
        service = ResearchRunService(
            calendar_service=FakeCalendarService(make_plans()),
            repository=repository,
            snapshot_service=FakeSnapshotService(),
            universe_service=FakeUniverseService(),
            scoring_service=AllEmptyScoringService(),
            scheduler_service=FakeSchedulerService(),
            run_id_factory=lambda: "run-001",
        )
        run = await service.submit(make_request())

        result = await service.execute(run.run_id)

        assert result.status.value == "partial_success"
        assert result.completed_signal_dates == 0
        assert result.data_unavailable_signal_dates == [
            {
                "signal_date": "2024-01-31",
                "reason": "no_eligible_candidates",
                "snapshot_exclusions": {"missing_required_data": 2},
                "universe_exclusions": {"listing_age": 1},
            },
            {
                "signal_date": "2024-02-29",
                "reason": "no_eligible_candidates",
                "snapshot_exclusions": {},
                "universe_exclusions": {},
            },
        ]

    asyncio.run(scenario())


def test_submit_persists_all_plans_and_schedules_only_run_id():
    """若调度任务捕获服务状态或遗漏完整计划，此测试应失败。"""

    async def scenario():
        service, repository, _, scheduler = make_service()

        run = await service.submit(make_request())

        assert run.run_id == "run-001"
        saved = await repository.get_run(run.run_id)
        assert saved["status"] == ResearchRunStatus.QUEUED
        assert saved["total_signal_dates"] == 2
        assert saved["plans"] == [
            {
                "signal_date": date(2024, 1, 31),
                "execution_date": date(2024, 2, 1),
            },
            {
                "signal_date": date(2024, 2, 29),
                "execution_date": date(2024, 3, 1),
            },
        ]
        assert scheduler.jobs == [
            (
                execute_research_run,
                "date",
                {
                    "id": "quant_research_run:run-001",
                    "kwargs": {"run_id": "run-001"},
                    "replace_existing": True,
                },
            )
        ]

    asyncio.run(scenario())


def test_submit_persists_portfolio_parameters_in_experiment_definition():
    """研究提交忽略请求组合参数或版本规则时，此测试应失败。"""

    async def scenario():
        service, repository, _, _ = make_service()
        request = ResearchRunRequest(
            start_date=date(2024, 1, 1),
            end_date=date(2024, 2, 29),
            frequency="weekly",
            top_n=10,
            initial_cash=100_000,
        )

        run = await service.submit(request)
        inserted_run = await repository.get_run(run.run_id)

        assert inserted_run["definition"]["top_n"] == 10
        assert inserted_run["definition"]["initial_cash"] == 100_000
        assert inserted_run["definition"]["execution_rules_version"] == "total_return_v2"
        assert (
            inserted_run["definition"]["corporate_action_mode"]
            == "qfq_total_return_chain_v1"
        )

    asyncio.run(scenario())


def test_default_mongo_repository_encodes_all_persisted_dates_as_iso_strings():
    """若运行、进度或快照日期以 BSON 不支持的 date 写入，此测试应失败。"""

    async def scenario():
        database = BsonCheckingDatabase()
        repository = _MongoResearchRunRepository(database)

        await repository.create_run(
            {
                "run_id": "run-bson",
                "research_source": "tushare",
                "start_date": date(2024, 1, 1),
                "end_date": date(2024, 2, 29),
                "plans": [
                    {
                        "signal_date": date(2024, 1, 31),
                        "execution_date": date(2024, 2, 1),
                    }
                ],
            }
        )
        await repository.update_run(
            "run-bson", {"current_signal_date": date(2024, 1, 31)}
        )
        assert await repository.update_run_if_not_cancelled(
            "run-bson", {"finished_at": datetime(2024, 2, 29, tzinfo=timezone.utc)}
        )
        await repository.upsert_snapshots(
            [
                {
                    "strategy_version": "strategy-v1",
                    "data_version": "data-v1",
                    "research_source": "tushare",
                    "signal_trade_date": date(2024, 1, 31),
                    "planned_execution_date": date(2024, 2, 1),
                    "symbol": "600000",
                    "universe_mode": "transitional",
                    "rank": 1,
                }
            ]
        )

        inserted_run = database["quant_research_runs"].inserted[0]
        assert inserted_run["start_date"] == "2024-01-01"
        assert inserted_run["end_date"] == "2024-02-29"
        assert inserted_run["plans"] == [
            {"signal_date": "2024-01-31", "execution_date": "2024-02-01"}
        ]
        progress_update = database["quant_research_runs"].updated[0][1]["$set"]
        assert progress_update["current_signal_date"] == "2024-01-31"
        conditional_update = database["quant_research_runs"].updated[1]
        assert conditional_update[0] == {
            "run_id": "run-bson",
            "cancel_requested": {"$ne": True},
        }
        assert conditional_update[1]["$set"]["finished_at"] == datetime(
            2024, 2, 29, tzinfo=timezone.utc
        )
        snapshot_update = database["quant_research_factor_snapshots"].updated[0]
        assert snapshot_update[0]["signal_trade_date"] == "2024-01-31"
        assert snapshot_update[1]["$set"]["planned_execution_date"] == "2024-02-01"

    asyncio.run(scenario())


def test_default_mongo_repository_round_trips_snapshot_date_contract():
    """若 ISO 存储导致 date 查询不命中或日期列表泄漏字符串，此测试应失败。"""

    async def scenario():
        repository = _MongoResearchRunRepository(BsonCheckingDatabase())
        await repository.upsert_snapshots(
            [
                {
                    "strategy_version": "strategy-v1",
                    "data_version": "data-v1",
                    "research_source": "tushare",
                    "signal_trade_date": date(2024, 1, 31),
                    "planned_execution_date": date(2024, 2, 1),
                    "symbol": "600000",
                    "universe_mode": "transitional",
                    "rank": 1,
                }
            ]
        )

        snapshots = await repository.get_ranked_snapshot(
            "strategy-v1", "data-v1", date(2024, 1, 31)
        )
        snapshot_dates = await repository.list_snapshot_dates(
            "strategy-v1", "data-v1"
        )

        assert len(snapshots) == 1
        assert snapshots[0]["signal_trade_date"] == date(2024, 1, 31)
        assert snapshots[0]["planned_execution_date"] == date(2024, 2, 1)
        assert snapshot_dates == [date(2024, 1, 31)]

    asyncio.run(scenario())


def test_default_mongo_repository_requires_v3_snapshot_construction_fields():
    async def scenario():
        repository = _MongoResearchRunRepository(BsonCheckingDatabase())
        snapshot = {
            "experiment_id": "experiment-v3",
            "strategy_version": "a_share_defensive_multifactor_v3",
            "data_version": "data-v3",
            "research_source": "tushare",
            "signal_trade_date": date(2024, 1, 31),
            "planned_execution_date": date(2024, 2, 1),
            "symbol": "600000",
            "universe_mode": "transitional",
            "rank": 1,
            "industry": "银行",
            "factor_scores": {
                "quality_score": 80.0,
                "robust_trend_score": 60.0,
                "low_volatility_score": 90.0,
                "value_score": 70.0,
                "volatility_60d": 0.12,
                "composite_score": 70.0,
            },
        }

        await repository.insert_experiment_snapshots([snapshot])
        with pytest.raises(ValueError, match="factor_scores.composite_score"):
            await repository.insert_experiment_snapshots(
                [{**snapshot, "symbol": "600001", "factor_scores": {}}]
            )

    asyncio.run(scenario())


def test_execute_writes_a_checkpoint_after_each_signal_date():
    """若某个成功信号日不写检查点、心跳或全量快照，此测试应失败。"""

    async def scenario():
        service, repository, snapshot_service, _ = make_service()
        run = await service.submit(make_request())

        await service.execute(run.run_id)

        saved = await service.get(run.run_id)
        assert saved.status == ResearchRunStatus.SUCCEEDED
        assert saved.completed_signal_dates == 2
        assert set(saved.checkpoints) == {"2024-01-31", "2024-02-29"}
        assert all(
            checkpoint["status"] == "completed"
            for checkpoint in saved.checkpoints.values()
        )
        assert snapshot_service.loaded_dates == [
            date(2024, 1, 31),
            date(2024, 2, 29),
        ]
        assert [snapshot["signal_trade_date"] for snapshot in repository.snapshots] == [
            date(2024, 1, 31),
            date(2024, 2, 29),
        ]
        stages = [updates.get("stage") for _, updates in repository.update_history]
        assert "loading_data" in stages
        assert "calculating_factors" in stages
        assert "writing_snapshots" in stages
        assert all(snapshot["rank"] == 1 for snapshot in repository.snapshots)

    asyncio.run(scenario())


def test_execute_persists_v3_portfolio_construction_snapshot_fields():
    async def scenario():
        service, repository, _, _ = make_service()
        request = ResearchRunRequest(
            start_date=date(2024, 1, 1),
            end_date=date(2024, 2, 29),
            frequency="weekly",
            strategy_version="a_share_defensive_multifactor_v3",
            top_n=10,
            initial_cash=100_000,
        )
        run = await service.submit(request)

        await service.execute(run.run_id)

        snapshot = repository.snapshots[0]
        assert snapshot["industry"] == "银行"
        assert snapshot["factor_scores"]["volatility_60d"] == 0.12
        assert snapshot["factor_scores"]["composite_score"] == 70.0
        assert snapshot["factor_scores"]["quality_score"] == 80.0
        assert snapshot["factor_scores"]["robust_trend_score"] == 60.0
        assert snapshot["factor_scores"]["low_volatility_score"] == 90.0
        assert snapshot["factor_scores"]["value_score"] == 70.0
        assert "volatility_60d" not in snapshot
        assert "composite_score" not in snapshot

    asyncio.run(scenario())


def test_resume_skips_completed_dates_and_retries_failed_dates():
    """若恢复运行重跑已完成日期或漏掉失败日期，此测试应失败。"""

    async def scenario():
        service, repository, snapshot_service, _ = make_service()
        run = await service.submit(make_request())
        await repository.update_run(
            run.run_id,
            {
                "status": ResearchRunStatus.FAILED,
                "completed_signal_dates": 1,
                "checkpoints": {
                    "2024-01-31": {"status": "completed"},
                    "2024-02-29": {"status": "failed", "error": "数据缺失"},
                },
            },
        )

        resumed = await service.resume(run.run_id)

        assert resumed.status == ResearchRunStatus.SUCCEEDED
        assert resumed.completed_signal_dates == 2
        assert snapshot_service.loaded_dates == [date(2024, 2, 29)]

    asyncio.run(scenario())


def test_cancel_prevents_the_next_signal_date_from_starting():
    """若取消标记未在信号日前检查或最终状态不是 cancelled，此测试应失败。"""

    async def scenario():
        service, _, snapshot_service, _ = make_service()
        run = await service.submit(make_request())

        cancelled = await service.cancel(run.run_id)
        executed = await service.execute(run.run_id)

        assert cancelled.status == ResearchRunStatus.CANCELLED
        assert executed.status == ResearchRunStatus.CANCELLED
        assert snapshot_service.loaded_dates == []

    asyncio.run(scenario())


def test_cancel_during_the_last_signal_date_is_not_overwritten_by_summary():
    """若最后一日处理中收到的取消被最终汇总覆盖，此测试应失败。"""

    async def scenario():
        service, repository, snapshot_service, _ = make_service()
        repository.cancel_after_snapshot_writes = 2
        run = await service.submit(make_request())

        saved = await service.execute(run.run_id)

        assert saved.status == ResearchRunStatus.CANCELLED
        assert snapshot_service.loaded_dates == [
            date(2024, 1, 31),
            date(2024, 2, 29),
        ]

    asyncio.run(scenario())


def test_cancel_between_final_read_and_status_write_wins_atomically():
    """若最终读取后到状态写入前的取消仍被汇总覆盖，此测试应失败。"""

    async def scenario():
        service, repository, _, _ = make_service()
        repository.cancel_during_finalize = True
        run = await service.submit(make_request())

        saved = await service.execute(run.run_id)

        assert saved.cancel_requested is True
        assert saved.status == ResearchRunStatus.CANCELLED

    asyncio.run(scenario())


def test_a_failed_date_is_recorded_and_mixed_results_are_partial_success():
    """若单日错误终止后续日期或混合结果未标记部分成功，此测试应失败。"""

    async def scenario():
        service, _, snapshot_service, _ = make_service(
            failing_dates={date(2024, 1, 31)}
        )
        run = await service.submit(make_request())

        saved = await service.execute(run.run_id)

        assert saved.status == ResearchRunStatus.PARTIAL_SUCCESS
        assert saved.completed_signal_dates == 1
        assert snapshot_service.loaded_dates == [
            date(2024, 1, 31),
            date(2024, 2, 29),
        ]
        assert saved.checkpoints["2024-01-31"] == {
            "status": "failed",
            "error": "2024-01-31 数据缺失",
        }
        assert saved.checkpoints["2024-02-29"]["status"] == "completed"

    asyncio.run(scenario())


def test_all_failed_dates_mark_the_run_failed():
    """若全部日期失败仍被标记为部分成功，此测试应失败。"""

    async def scenario():
        service, _, _, _ = make_service(failing_dates={plan.signal_date for plan in make_plans()})
        run = await service.submit(make_request())

        saved = await service.execute(run.run_id)

        assert saved.status == ResearchRunStatus.FAILED
        assert saved.completed_signal_dates == 0

    asyncio.run(scenario())


def test_stale_running_heartbeat_is_failed_without_automatic_resume():
    """若启动清理遗漏超十分钟心跳、误伤新心跳或自动恢复，此测试应失败。"""
    fixed_now = datetime(2026, 8, 9, 9, 0, tzinfo=timezone.utc)

    async def scenario():
        service, repository, snapshot_service, scheduler = make_service(now=fixed_now)
        stale = await service.submit(make_request())
        repository.runs[stale.run_id].update(
            {
                "status": ResearchRunStatus.RUNNING,
                "heartbeat_at": fixed_now - timedelta(minutes=11),
            }
        )
        repository.runs["run-fresh"] = {
            **deepcopy(repository.runs[stale.run_id]),
            "run_id": "run-fresh",
            "heartbeat_at": fixed_now - timedelta(minutes=9),
        }
        scheduler.jobs.clear()

        marked = await service.mark_stale_running_runs()

        assert marked == 1
        assert repository.runs[stale.run_id]["status"] == ResearchRunStatus.FAILED
        assert repository.runs[stale.run_id]["error_summary"] == "服务中断，可从检查点恢复"
        assert repository.runs["run-fresh"]["status"] == ResearchRunStatus.RUNNING
        assert scheduler.jobs == []
        assert snapshot_service.loaded_dates == []

    asyncio.run(scenario())
