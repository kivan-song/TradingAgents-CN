"""可检查点恢复的批量因子研究运行服务。"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.models.quant_research import (
    ResearchRunDetail,
    ResearchRunRequest,
    ResearchRunStage,
    ResearchRunStatus,
)
from app.services.quant_research.data_snapshot_service import DataSnapshotService
from app.services.quant_research.experiment_service import ExperimentService
from app.services.quant_research.research_calendar_service import ResearchCalendarService
from app.services.quant_research.research_service import ResearchService
from app.services.quant_research.snapshot_repository import SnapshotRepository
from app.services.quant_research.universe_service import UniverseService


class ResearchRunRecord(dict):
    """保留完整检查点字段，并兼容服务层常用的属性读取。"""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.setdefault("data_unavailable_signal_dates", [])

    def __getattr__(self, name: str) -> Any:
        if name == "completed_dates":
            name = "completed_signal_dates"
        try:
            value = self[name]
            if name == "status" and isinstance(value, str):
                return ResearchRunStatus(value)
            return value
        except KeyError as error:
            raise AttributeError(name) from error


class _MongoResearchRunRepository(SnapshotRepository):
    """为既有快照仓储补充运行查询能力。"""

    async def create_run(self, run: Mapping[str, Any] | Any) -> str:
        return await super().create_run(_normalize_persisted_dates(run))

    async def update_run(self, run_id: str, updates: Mapping[str, Any]) -> bool:
        return await super().update_run(
            run_id, _normalize_persisted_dates(updates)
        )

    async def update_run_if_not_cancelled(
        self, run_id: str, updates: Mapping[str, Any]
    ) -> bool:
        document = _normalize_persisted_dates(updates)
        self._require_tushare(document)
        document["research_source"] = self.research_source
        document["updated_at"] = datetime.now(timezone.utc)
        result = await self._runs.update_one(
            {"run_id": run_id, "cancel_requested": {"$ne": True}},
            {"$set": document},
        )
        return result.matched_count == 1

    async def upsert_snapshots(
        self, snapshots: list[Mapping[str, Any] | Any]
    ) -> int:
        return await super().upsert_snapshots(
            [_normalize_persisted_dates(snapshot) for snapshot in snapshots]
        )

    async def insert_experiment_snapshots(
        self, snapshots: list[Mapping[str, Any] | Any]
    ) -> int:
        return await super().insert_experiment_snapshots(
            [_normalize_persisted_dates(snapshot) for snapshot in snapshots]
        )

    async def list_snapshot_dates(
        self, strategy_version: str, data_version: str
    ) -> list[date]:
        stored_dates = await super().list_snapshot_dates(
            strategy_version, data_version
        )
        return sorted(_as_date(stored_date) for stored_date in stored_dates)

    async def get_ranked_snapshot(
        self,
        strategy_version: str,
        data_version: str,
        signal_date: Any,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        documents = await super().get_ranked_snapshot(
            strategy_version,
            data_version,
            _normalize_persisted_dates(signal_date),
            limit=limit,
        )
        for document in documents:
            for field in ("signal_trade_date", "planned_execution_date"):
                if document.get(field) is not None:
                    document[field] = _as_date(document[field])
        return documents

    async def get_run(self, run_id: str) -> dict[str, Any] | None:
        document = await self._runs.find_one({"run_id": run_id}, {"_id": 0})
        return dict(document) if document is not None else None

    async def list_runs(self) -> list[dict[str, Any]]:
        cursor = self._runs.find({}, {"_id": 0}).sort("updated_at", -1)
        return await cursor.to_list(length=None)


class _MongoResearchCalendarService:
    """从固定研究日线中读取开市日，再复用研究日历规划逻辑。"""

    def __init__(self, database: Any):
        self._database = database

    async def plan_rebalances(self, start_date: date, end_date: date, frequency: Any):
        query_end = end_date + timedelta(days=31)
        trading_days = await self._database["stock_daily_quotes"].distinct(
            "trade_date",
            {
                "period": "daily",
                "data_source": "tushare",
                "trade_date": {
                    "$gte": start_date.isoformat(),
                    "$lte": query_end.isoformat(),
                },
            },
        )
        calendar = ResearchCalendarService(_as_date(day) for day in trading_days)
        return calendar.plan_rebalances(start_date, end_date, frequency)


class ResearchRunService:
    """提交、执行和恢复批量因子研究运行。"""

    stale_after = timedelta(minutes=10)
    interrupted_error = "服务中断，可从检查点恢复"

    def __init__(
        self,
        *,
        calendar_service: Any | None = None,
        repository: Any | None = None,
        snapshot_service: Any | None = None,
        universe_service: Any | None = None,
        scoring_service: Any | None = None,
        scheduler_service: Any | None = None,
        now: Callable[[], datetime] | None = None,
        run_id_factory: Callable[[], str] | None = None,
    ):
        database = None
        if calendar_service is None or repository is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        self.calendar_service = calendar_service or _MongoResearchCalendarService(database)
        self.repository = repository or _MongoResearchRunRepository(database)
        self.snapshot_service = snapshot_service or DataSnapshotService(database)
        self.universe_service = universe_service or UniverseService()
        self.scoring_service = scoring_service or ResearchService()
        self.scheduler_service = scheduler_service
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._run_id_factory = run_id_factory or (lambda: uuid4().hex)

    async def submit(self, request: ResearchRunRequest) -> ResearchRunRecord:
        plans = await _maybe_await(
            self.calendar_service.plan_rebalances(
                request.start_date, request.end_date, request.frequency
            )
        )
        run_id = self._run_id_factory()
        detail = ResearchRunDetail(
            run_id=run_id,
            strategy_version=request.strategy_version,
            data_version=request.end_date.isoformat(),
            research_source=request.research_source,
            frequency=request.frequency,
            status=ResearchRunStatus.QUEUED,
            stage=ResearchRunStage.PLANNING,
            start_date=request.start_date,
            end_date=request.end_date,
            total_signal_dates=len(plans),
            completed_signal_dates=0,
            universe_mode="transitional",
        )
        document = detail.model_dump(mode="python") | {
            "plans": [
                {
                    "signal_date": plan.signal_date,
                    "execution_date": plan.execution_date,
                }
                for plan in plans
            ],
            "checkpoints": {},
            "cancel_requested": False,
            "failed_signal_dates": [],
            "data_unavailable_signal_dates": [],
        }
        experiment = ExperimentService().create(
            {
                "strategy_id": request.strategy_version,
                "start_date": request.start_date.isoformat(),
                "end_date": request.end_date.isoformat(),
                "frequency": request.frequency.value,
                "top_n": request.top_n,
                "initial_cash": request.initial_cash,
                "universe_mode": "transitional",
                "execution_rules_version": "total_return_v2",
                "corporate_action_mode": "qfq_total_return_chain_v1",
                "data_version": document["data_version"],
            }
        )
        document.update(experiment)
        await self.repository.create_run(document)
        scheduler = self.scheduler_service
        if scheduler is None:
            from app.services.scheduler_service import get_scheduler_service

            scheduler = get_scheduler_service()
        job_scheduler = getattr(scheduler, "scheduler", scheduler)
        await _maybe_await(
            job_scheduler.add_job(
                execute_research_run,
                "date",
                id=f"quant_research_run:{run_id}",
                kwargs={"run_id": run_id},
                replace_existing=True,
            )
        )
        return ResearchRunRecord(document)

    async def execute(self, run_id: str) -> ResearchRunRecord:
        run = await self._require_run(run_id)
        if run.get("cancel_requested"):
            await self._mark_cancelled(run_id)
            return await self._require_run(run_id)

        await self.repository.update_run(
            run_id,
            {
                "status": ResearchRunStatus.RUNNING.value,
                "stage": ResearchRunStage.LOADING_DATA.value,
                "heartbeat_at": self._now(),
                "error_summary": None,
                "finished_at": None,
            },
        )

        for plan in run.get("plans", []):
            signal_date = _as_date(plan["signal_date"])
            signal_key = signal_date.isoformat()
            latest = await self._require_run(run_id)
            if latest.get("checkpoints", {}).get(signal_key, {}).get("status") == "completed":
                continue
            if latest.get("cancel_requested"):
                await self._mark_cancelled(run_id)
                return await self._require_run(run_id)

            await self._update_progress(
                run_id, ResearchRunStage.LOADING_DATA, signal_date
            )
            try:
                securities, snapshot_exclusions = await self.snapshot_service.load_snapshot(
                    signal_date
                )
                universe, universe_exclusions = await _maybe_await(
                    self.universe_service.build(securities, signal_date)
                )
                await self._update_progress(
                    run_id, ResearchRunStage.CALCULATING_FACTORS, signal_date
                )
                score_snapshot = getattr(self.scoring_service, "score_snapshot", None)
                if score_snapshot is None:
                    score_snapshot = self.scoring_service.score
                parameter_count = len(inspect.signature(score_snapshot).parameters)
                scored = await _maybe_await(
                    score_snapshot(universe, latest["strategy_version"])
                    if parameter_count >= 2
                    else score_snapshot(universe)
                )
                if not scored:
                    await self._save_checkpoint(
                        run_id,
                        signal_key,
                        {
                            "status": ResearchRunStatus.DATA_UNAVAILABLE.value,
                            "reason": "no_eligible_candidates",
                            "snapshot_exclusions": dict(snapshot_exclusions),
                            "universe_exclusions": dict(universe_exclusions),
                        },
                    )
                    continue
                await self._update_progress(
                    run_id, ResearchRunStage.WRITING_SNAPSHOTS, signal_date
                )
                snapshots = self._build_snapshots(
                    latest,
                    plan,
                    scored,
                    snapshot_exclusions,
                    universe_exclusions,
                )
                insert_snapshots = getattr(
                    self.repository, "insert_experiment_snapshots", None
                )
                if insert_snapshots is None:
                    await self.repository.upsert_snapshots(snapshots)
                else:
                    await insert_snapshots(snapshots)
                await self._save_checkpoint(run_id, signal_key, {"status": "completed"})
            except Exception as error:
                await self._save_checkpoint(
                    run_id,
                    signal_key,
                    {"status": "failed", "error": str(error)},
                )

        latest = await self._require_run(run_id)
        if latest.get("cancel_requested"):
            await self._mark_cancelled(run_id)
            return await self._require_run(run_id)
        await self._finalize(run_id)
        return await self._require_run(run_id)

    async def resume(self, run_id: str) -> ResearchRunRecord:
        await self.prepare_resume(run_id)
        return await self.execute(run_id)

    async def prepare_resume(self, run_id: str) -> ResearchRunRecord:
        """仅重置运行状态；由调用方决定何时执行长耗时研究。"""
        await self._require_run(run_id)
        await self.repository.update_run(
            run_id,
            {
                "status": ResearchRunStatus.QUEUED.value,
                "stage": ResearchRunStage.PLANNING.value,
                "cancel_requested": False,
                "error_summary": None,
            },
        )
        return await self._require_run(run_id)

    async def cancel(self, run_id: str) -> ResearchRunRecord:
        await self._require_run(run_id)
        await self.repository.update_run(
            run_id,
            {
                "cancel_requested": True,
                "status": ResearchRunStatus.CANCELLED.value,
                "heartbeat_at": self._now(),
                "finished_at": self._now(),
            },
        )
        return await self._require_run(run_id)

    async def get(self, run_id: str) -> ResearchRunRecord | None:
        run = await self._repository_get(run_id)
        return ResearchRunRecord(run) if run is not None else None

    async def list_runs(self) -> list[ResearchRunRecord]:
        runs = await self.repository.list_runs()
        return [ResearchRunRecord(run) for run in runs]

    async def mark_stale_running_runs(self) -> int:
        cutoff = _as_utc(self._now()) - self.stale_after
        marked = 0
        for run in await self.repository.list_runs():
            if run.get("status") != ResearchRunStatus.RUNNING:
                continue
            heartbeat = run.get("heartbeat_at")
            if heartbeat is None or _as_utc(_as_datetime(heartbeat)) >= cutoff:
                continue
            await self.repository.update_run(
                run["run_id"],
                {
                    "status": ResearchRunStatus.FAILED.value,
                    "stage": ResearchRunStage.SUMMARIZING.value,
                    "error_summary": self.interrupted_error,
                    "finished_at": self._now(),
                },
            )
            marked += 1
        return marked

    async def _require_run(self, run_id: str) -> ResearchRunRecord:
        run = await self.get(run_id)
        if run is None:
            raise KeyError(f"研究运行不存在：{run_id}")
        return run

    async def _repository_get(self, run_id: str) -> dict[str, Any] | None:
        getter = getattr(self.repository, "get_run", None) or getattr(
            self.repository, "get", None
        )
        if getter is None:
            raise TypeError("运行仓储必须提供 get_run(run_id)")
        return await getter(run_id)

    async def _update_progress(
        self, run_id: str, stage: ResearchRunStage, signal_date: date
    ) -> None:
        await self.repository.update_run(
            run_id,
            {
                "stage": stage.value,
                "current_signal_date": signal_date,
                "heartbeat_at": self._now(),
            },
        )

    async def _save_checkpoint(
        self, run_id: str, signal_key: str, checkpoint: dict[str, Any]
    ) -> None:
        run = await self._require_run(run_id)
        checkpoints = dict(run.get("checkpoints", {}))
        checkpoints[signal_key] = checkpoint
        completed = sum(
            item.get("status") == "completed" for item in checkpoints.values()
        )
        failed = [
            {"signal_date": key, "error": item.get("error", "")}
            for key, item in checkpoints.items()
            if item.get("status") == "failed"
        ]
        data_unavailable = [
            {
                "signal_date": key,
                "reason": item.get("reason", "no_eligible_candidates"),
                "snapshot_exclusions": dict(item.get("snapshot_exclusions", {})),
                "universe_exclusions": dict(item.get("universe_exclusions", {})),
            }
            for key, item in checkpoints.items()
            if item.get("status") == ResearchRunStatus.DATA_UNAVAILABLE.value
        ]
        await self.repository.update_run(
            run_id,
            {
                "checkpoints": checkpoints,
                "completed_signal_dates": completed,
                "failed_signal_dates": failed,
                "data_unavailable_signal_dates": data_unavailable,
                "heartbeat_at": self._now(),
            },
        )

    async def _mark_cancelled(self, run_id: str) -> None:
        await self.repository.update_run(
            run_id,
            {
                "status": ResearchRunStatus.CANCELLED.value,
                "stage": ResearchRunStage.SUMMARIZING.value,
                "heartbeat_at": self._now(),
                "finished_at": self._now(),
            },
        )

    async def _finalize(self, run_id: str) -> None:
        run = await self._require_run(run_id)
        checkpoints = run.get("checkpoints", {})
        completed = sum(
            item.get("status") == "completed" for item in checkpoints.values()
        )
        failed = sum(item.get("status") == "failed" for item in checkpoints.values())
        data_unavailable = any(
            item.get("status") == ResearchRunStatus.DATA_UNAVAILABLE.value
            for item in checkpoints.values()
        )
        if failed == 0 and not data_unavailable:
            status = ResearchRunStatus.SUCCEEDED
        elif completed or data_unavailable:
            status = ResearchRunStatus.PARTIAL_SUCCESS
        else:
            status = ResearchRunStatus.FAILED
        updates = {
            "status": status.value,
            "stage": ResearchRunStage.SUMMARIZING.value,
            "completed_signal_dates": completed,
            "current_signal_date": None,
            "heartbeat_at": self._now(),
            "finished_at": self._now(),
        }
        conditional_update = getattr(
            self.repository, "update_run_if_not_cancelled", None
        )
        if conditional_update is None:
            latest = await self._require_run(run_id)
            if latest.get("cancel_requested"):
                await self._mark_cancelled(run_id)
                return
            await self.repository.update_run(run_id, updates)
            latest = await self._require_run(run_id)
            if latest.get("cancel_requested"):
                await self._mark_cancelled(run_id)
            return
        updated = await conditional_update(run_id, updates)
        if not updated:
            await self._mark_cancelled(run_id)

    @staticmethod
    def _build_snapshots(
        run: Mapping[str, Any],
        plan: Mapping[str, Any],
        scored: list[Mapping[str, Any]],
        snapshot_exclusions: Mapping[str, int],
        universe_exclusions: Mapping[str, int],
    ) -> list[dict[str, Any]]:
        snapshots = []
        for rank, security in enumerate(scored, start=1):
            factor_scores = {
                key: float(value)
                for key, value in security.items()
                if key.endswith("_score") and isinstance(value, (int, float))
            }
            for key in ("volatility_60d", "composite_score"):
                value = security.get(key)
                if isinstance(value, (int, float)):
                    factor_scores[key] = float(value)
            snapshots.append(
                {
                    "run_id": run["run_id"],
                    "experiment_id": run["experiment_id"],
                    "strategy_version": run["strategy_version"],
                    "data_version": run["data_version"],
                    "research_source": run.get("research_source", "tushare"),
                    "frequency": run["frequency"],
                    "signal_trade_date": _as_date(plan["signal_date"]),
                    "planned_execution_date": _as_date(plan["execution_date"]),
                    "symbol": str(security.get("symbol") or security.get("code")),
                    "rank": int(security.get("rank", rank)),
                    "industry": str(security.get("industry") or "未知"),
                    "factor_scores": factor_scores,
                    "universe_mode": security.get(
                        "universe_mode", run.get("universe_mode", "transitional")
                    ),
                    "snapshot_exclusions": dict(snapshot_exclusions),
                    "universe_exclusions": dict(universe_exclusions),
                }
            )
        return snapshots


async def execute_research_run(run_id: str) -> ResearchRunRecord:
    """供 APScheduler 按 run_id 重建服务并执行，禁止捕获进程内状态。"""

    return await ResearchRunService().execute(run_id)


async def mark_stale_research_runs() -> int:
    """应用启动时只标记陈旧运行，不自动恢复。"""

    return await ResearchRunService().mark_stale_running_runs()


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _as_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_persisted_dates(value: Any) -> Any:
    """在 Mongo 仓储边界将 BSON 不支持的 date 统一为 ISO 字符串。"""

    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {
            key: _normalize_persisted_dates(item) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_normalize_persisted_dates(item) for item in value]
    if hasattr(value, "model_dump"):
        return _normalize_persisted_dates(value.model_dump(mode="python"))
    return value
