import asyncio
from copy import deepcopy
from datetime import date

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.models.quant_research import ResearchRunRequest, ResearchRunStatus
from app.routers.auth_db import get_current_user
from app.routers.quant_research import router
from app.services.quant_research.research_calendar_service import RebalancePlan
from app.services.quant_research.research_run_service import ResearchRunService


class _MemoryRepository:
    """仅供集成验收使用的内存仓储，不连接 MongoDB。"""

    def __init__(self):
        self.runs = {}
        self.snapshots = []

    async def create_run(self, run):
        self.runs[run["run_id"]] = deepcopy(dict(run))
        return run["run_id"]

    async def update_run(self, run_id, updates):
        self.runs[run_id].update(deepcopy(dict(updates)))
        return True

    async def update_run_if_not_cancelled(self, run_id, updates):
        if self.runs[run_id].get("cancel_requested"):
            return False
        return await self.update_run(run_id, updates)

    async def get_run(self, run_id):
        run = self.runs.get(run_id)
        return deepcopy(run) if run else None

    async def list_runs(self):
        return [deepcopy(run) for run in self.runs.values()]

    async def upsert_snapshots(self, snapshots):
        self.snapshots.extend(deepcopy(list(snapshots)))
        return len(snapshots)

    async def list_snapshot_dates(self, strategy_version, data_version):
        return sorted(
            {
                row["signal_trade_date"]
                for row in self.snapshots
                if row["strategy_version"] == strategy_version
                and row["data_version"] == data_version
            }
        )

    async def get_ranked_snapshot(
        self, strategy_version, data_version, signal_date, limit=None
    ):
        rows = sorted(
            (
                deepcopy(row)
                for row in self.snapshots
                if row["strategy_version"] == strategy_version
                and row["data_version"] == data_version
                and row["signal_trade_date"] == signal_date
            ),
            key=lambda row: row["rank"],
        )
        return rows if limit is None else rows[:limit]


class _SeededCalendar:
    def plan_rebalances(self, start_date, end_date, frequency):
        return [
            RebalancePlan(date(2024, 1, 31), date(2024, 2, 1)),
            RebalancePlan(date(2024, 2, 29), date(2024, 3, 1)),
        ]


class _SeededSnapshotService:
    """两个信号日均只返回公告日不晚于信号日的两只股票。"""

    def __init__(self):
        self.load_calls = []
        self.raw_securities = [
            {"code": "600000", "name": "甲公司", "announcement_date": "2024-01-20"},
            {"code": "600001", "name": "乙公司", "announcement_date": "2024-01-25"},
            {"code": "600002", "name": "晚公告公司", "announcement_date": "2024-03-01"},
        ]

    async def load_snapshot(self, signal_date):
        self.load_calls.append(signal_date)
        available = [
            security
            for security in self.raw_securities
            if date.fromisoformat(security["announcement_date"]) <= signal_date
        ]
        return (
            available,
            {"公告日过晚": 1},
        )


class _SeededUniverseService:
    def build(self, securities, signal_date):
        assert {item["code"] for item in securities} == {"600000", "600001"}
        return securities, {}


class _SeededScoringService:
    def score_snapshot(self, securities):
        return [
            {
                **security,
                "rank": rank,
                "composite_score": float(100 - rank),
                "universe_mode": "transitional",
            }
            for rank, security in enumerate(securities, start=1)
        ]


class _NoopScheduler:
    def add_job(self, *args, **kwargs):
        return None


def test_monthly_run_persists_two_snapshots_and_snapshot_api_is_read_only(monkeypatch):
    """若批量运行未持久化两个信号日、成交日或快照 API 重新计算，此测试应失败。"""

    async def scenario():
        repository = _MemoryRepository()
        snapshot_service = _SeededSnapshotService()
        service = ResearchRunService(
            calendar_service=_SeededCalendar(),
            repository=repository,
            snapshot_service=snapshot_service,
            universe_service=_SeededUniverseService(),
            scoring_service=_SeededScoringService(),
            scheduler_service=_NoopScheduler(),
            run_id_factory=lambda: "验收运行-001",
        )
        application = FastAPI()
        application.include_router(router, prefix="/api")
        application.dependency_overrides[get_current_user] = lambda: {"id": "验收用户"}
        monkeypatch.setattr("app.routers.quant_research.ResearchRunService", lambda: service)
        monkeypatch.setattr("app.routers.quant_research._snapshot_repository", lambda: repository)

        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                "/api/quant-research/research-runs",
                json={
                    "start_date": "2024-01-01",
                    "end_date": "2024-02-29",
                    "frequency": "monthly",
                    "strategy_version": "a_share_quality_value_momentum_v1",
                },
            )
            assert created.status_code == 200
            run_id = created.json()["data"]["run_id"]

            completed = await service.execute(run_id)
            assert completed.status == ResearchRunStatus.SUCCEEDED

            run_response = await client.get(f"/api/quant-research/research-runs/{run_id}")
            assert run_response.json()["data"]["completed_signal_dates"] == 2

            dates_response = await client.get(
                "/api/quant-research/snapshot-dates",
                params={
                    "strategy_version": "a_share_quality_value_momentum_v1",
                    "data_version": "2024-02-29",
                },
            )
            assert dates_response.json()["data"]["signal_dates"] == [
                "2024-01-31",
                "2024-02-29",
            ]

            calls_before_read = list(snapshot_service.load_calls)
            snapshot_response = await client.get(
                "/api/quant-research/snapshots",
                params={
                    "strategy_version": "a_share_quality_value_momentum_v1",
                    "data_version": "2024-02-29",
                    "signal_date": "2024-01-31",
                },
            )
            assert snapshot_response.status_code == 200
            candidates = snapshot_response.json()["data"]["candidates"]
            assert [candidate["symbol"] for candidate in candidates] == ["600000", "600001"]
            assert "600002" not in {candidate["symbol"] for candidate in candidates}
            assert [candidate["rank"] for candidate in candidates] == [1, 2]
            assert all(candidate["planned_execution_date"] == "2024-02-01" for candidate in candidates)
            assert all(candidate["universe_mode"] == "transitional" for candidate in candidates)
            assert candidates[0]["snapshot_exclusions"] == {"公告日过晚": 1}
            assert snapshot_service.load_calls == calls_before_read

    asyncio.run(scenario())


def test_default_research_run_uses_defensive_weekly_strategy_and_persists_definition(monkeypatch):
    """创建请求省略策略参数时，默认值与注册表防守型周频策略必须一致。"""

    async def scenario():
        repository = _MemoryRepository()
        service = ResearchRunService(
            calendar_service=_SeededCalendar(),
            repository=repository,
            snapshot_service=_SeededSnapshotService(),
            universe_service=_SeededUniverseService(),
            scoring_service=_SeededScoringService(),
            scheduler_service=_NoopScheduler(),
            run_id_factory=lambda: "防守策略默认运行-001",
        )
        application = FastAPI()
        application.include_router(router, prefix="/api")
        application.dependency_overrides[get_current_user] = lambda: {"id": "验收用户"}
        monkeypatch.setattr("app.routers.quant_research.ResearchRunService", lambda: service)

        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            strategy_response = await client.get("/api/quant-research/strategy")
            assert strategy_response.status_code == 200
            assert strategy_response.json()["data"]["id"] == "a_share_defensive_multifactor_v3"
            assert strategy_response.json()["data"]["top_n"] == 10
            assert strategy_response.json()["data"]["frequencies"] == ["weekly"]

            created = await client.post(
                "/api/quant-research/research-runs",
                json={"start_date": "2024-01-01", "end_date": "2024-02-29"},
            )

        assert created.status_code == 200
        payload = created.json()["data"]
        assert payload["strategy_version"] == "a_share_defensive_multifactor_v3"
        assert payload["frequency"] == "weekly"
        persisted = await repository.get_run(payload["run_id"])
        assert persisted["definition"] == {
            **persisted["definition"],
            "strategy_id": "a_share_defensive_multifactor_v3",
            "frequency": "weekly",
            "top_n": 10,
            "initial_cash": 100_000,
        }

    asyncio.run(scenario())


def test_research_run_request_uses_registry_constraints_and_preserves_legacy_strategy_defaults(monkeypatch):
    """策略注册表发生变更但请求仍能写入不兼容定义时，此测试应失败。"""

    async def scenario():
        repository = _MemoryRepository()
        service = ResearchRunService(
            calendar_service=_SeededCalendar(),
            repository=repository,
            snapshot_service=_SeededSnapshotService(),
            universe_service=_SeededUniverseService(),
            scoring_service=_SeededScoringService(),
            scheduler_service=_NoopScheduler(),
            run_id_factory=lambda: "策略约束验收运行-001",
        )
        application = FastAPI()
        application.include_router(router, prefix="/api")
        application.dependency_overrides[get_current_user] = lambda: {"id": "验收用户"}
        monkeypatch.setattr("app.routers.quant_research.ResearchRunService", lambda: service)

        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            strategies = await client.get("/api/quant-research/strategies")
            assert strategies.status_code == 200
            assert {item["id"] for item in strategies.json()["data"]} == {
                "a_share_equal_weight_v1",
                "a_share_quality_value_momentum_v1",
                "a_share_quality_value_robust_trend_v2",
                "a_share_defensive_multifactor_v3",
            }

            invalid_frequency = await client.post(
                "/api/quant-research/research-runs",
                json={
                    "start_date": "2024-01-01",
                    "end_date": "2024-02-29",
                    "strategy_version": "a_share_defensive_multifactor_v3",
                    "frequency": "monthly",
                    "top_n": 10,
                },
            )
            assert invalid_frequency.status_code == 422

            invalid_positions = await client.post(
                "/api/quant-research/research-runs",
                json={
                    "start_date": "2024-01-01",
                    "end_date": "2024-02-29",
                    "strategy_version": "a_share_defensive_multifactor_v3",
                    "frequency": "weekly",
                    "top_n": 11,
                },
            )
            assert invalid_positions.status_code == 422

            for strategy_version, frequency in [
                ("a_share_quality_value_momentum_v1", "monthly"),
                ("a_share_quality_value_robust_trend_v2", "weekly"),
            ]:
                legacy_run = await client.post(
                    "/api/quant-research/research-runs",
                    json={
                        "start_date": "2024-01-01",
                        "end_date": "2024-02-29",
                        "strategy_version": strategy_version,
                        "frequency": frequency,
                    },
                )
                assert legacy_run.status_code == 200
                persisted = await repository.get_run(legacy_run.json()["data"]["run_id"])
                assert persisted["definition"]["strategy_id"] == strategy_version
                assert persisted["definition"]["frequency"] == frequency
                assert persisted["definition"]["top_n"] == 30

    asyncio.run(scenario())
