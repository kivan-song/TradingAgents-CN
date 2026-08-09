import asyncio
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

from app.models.quant_research import ResearchRunRequest, ResearchRunStatus
from app.services.quant_research.research_calendar_service import RebalancePlan
from app.services.quant_research.research_run_service import (
    ResearchRunService,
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
        self.snapshot_writes = 0

    async def create_run(self, run):
        document = dict(run)
        self.runs[document["run_id"]] = deepcopy(document)
        return document["run_id"]

    async def update_run(self, run_id, updates):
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
                    "suspended": False,
                }
            ],
            {},
        )


class FakeUniverseService:
    def build(self, securities, signal_date):
        return list(securities), {}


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
