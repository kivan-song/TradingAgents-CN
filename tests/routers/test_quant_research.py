import asyncio
from datetime import date

import pytest
from fastapi import HTTPException

from app.models.quant_research import ResearchRunRequest, SnapshotPreviewRequest
from app.models.quant_research import (
    BacktestCompareRequest,
    BacktestComparisonResponse,
    BacktestRunListResponse,
    BacktestRunResponse,
)
from app.services.quant_research.backtest_run_service import BacktestTaskAlreadyActiveError
from app.routers.quant_research import (
    BacktestRunRequest,
    cancel_research_run,
    create_backtest,
    compare_backtests,
    create_research_run,
    get_research_run,
    list_research_runs,
    get_snapshot_dates,
    get_snapshots,
    get_data_status,
    get_strategy,
    preview_candidates,
    resume_research_run,
    router,
)
import app.routers.quant_research as quant_research_router


def test_strategy_endpoint_returns_default_strategy_for_authenticated_user():
    response = asyncio.run(get_strategy({"id": "user-1"}))

    assert response["success"] is True
    assert response["data"]["id"] == "a_share_defensive_multifactor_v3"
    assert response["data"]["frequencies"] == ["weekly"]
    assert response["data"]["top_n"] == 10


def test_data_status_endpoint_returns_service_status(monkeypatch):
    async def fake_status(self):
        return {"ready": True, "daily_quotes_count": 1_000}

    monkeypatch.setattr(
        "app.routers.quant_research.DataSnapshotService.get_data_status", fake_status
    )

    response = asyncio.run(get_data_status({"id": "user-1"}))

    assert response["success"] is True
    assert response["data"] == {"ready": True, "daily_quotes_count": 1_000}


def test_research_run_endpoints_delegate_to_run_service(monkeypatch):
    class FakeRunService:
        async def submit(self, request):
            assert request.research_source == "tushare"
            return {"run_id": "run-1", "status": "queued"}

        async def list_runs(self):
            return [{"run_id": "run-1"}]

        async def get(self, run_id):
            return {"run_id": run_id}

        async def prepare_resume(self, run_id):
            return {"run_id": run_id, "status": "running"}

        async def resume(self, run_id):
            return {"run_id": run_id, "status": "running"}

        async def cancel(self, run_id):
            return {"run_id": run_id, "status": "cancelled"}

    monkeypatch.setattr("app.routers.quant_research.ResearchRunService", FakeRunService)
    request = ResearchRunRequest(start_date=date(2024, 1, 1), end_date=date(2024, 1, 31))

    assert asyncio.run(create_research_run(request, {"id": "user-1"}))["data"]["run_id"] == "run-1"
    assert asyncio.run(list_research_runs({"id": "user-1"}))["data"][0]["run_id"] == "run-1"
    assert asyncio.run(get_research_run("run-1", {"id": "user-1"}))["data"]["run_id"] == "run-1"
    assert asyncio.run(resume_research_run("run-1", {"id": "user-1"}))["data"]["status"] == "running"
    assert asyncio.run(cancel_research_run("run-1", {"id": "user-1"}))["data"]["status"] == "cancelled"


def test_resume_endpoint_returns_before_long_running_research_finishes(monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()

    class FakeRunService:
        prepared = 0

        async def prepare_resume(self, run_id):
            self.__class__.prepared += 1
            return {"run_id": run_id, "status": "queued"}

        async def resume(self, run_id):
            started.set()
            await release.wait()
            return {"run_id": run_id, "status": "succeeded"}

    async def scenario():
        monkeypatch.setattr("app.routers.quant_research.ResearchRunService", FakeRunService)
        response = await asyncio.wait_for(
            resume_research_run("run-long", {"id": "user-1"}), timeout=0.05
        )
        assert response["data"] == {"run_id": "run-long", "status": "queued"}
        await asyncio.wait_for(started.wait(), timeout=0.05)
        assert FakeRunService.prepared == 1
        release.set()
        await asyncio.sleep(0)

    asyncio.run(scenario())


def test_create_backtest_returns_queued_task_without_waiting_for_execution(monkeypatch):
    started = asyncio.Event()
    release = asyncio.Event()

    class FakeBacktestService:
        async def create_task(self, _research_run_id):
            return {"backtest_id": "backtest-1", "research_run_id": "run-1", "status": "queued"}

        async def execute(self, _backtest_id):
            started.set()
            await release.wait()

    async def scenario():
        quant_research_router._backtest_jobs.clear()
        monkeypatch.setattr(quant_research_router, "_backtest_service", lambda: FakeBacktestService())
        response = await asyncio.wait_for(
            create_backtest(BacktestRunRequest(research_run_id="run-1"), {"id": "user-1"}),
            timeout=0.05,
        )
        assert response["data"]["status"] == "queued"
        await asyncio.wait_for(started.wait(), timeout=0.05)
        assert "backtest-1" in quant_research_router._backtest_jobs
        release.set()
        await asyncio.sleep(0)
        assert "backtest-1" not in quant_research_router._backtest_jobs

    asyncio.run(scenario())


def test_backtest_routes_expose_ok_envelopes_with_the_backtest_contract():
    routes = {route.path: route for route in router.routes}

    assert routes["/quant-research/backtests"].response_model is BacktestRunResponse
    assert routes["/quant-research/research-runs/{run_id}/backtests"].response_model is BacktestRunListResponse
    assert routes["/quant-research/backtests/{backtest_id}"].response_model is BacktestRunResponse
    assert routes["/quant-research/backtests/compare"].response_model is BacktestComparisonResponse


def test_compare_backtests_returns_comparison_envelope_and_preserves_not_found_contract(monkeypatch):
    class FakeComparisonService:
        async def compare(self, backtest_ids):
            if "missing" in backtest_ids:
                raise KeyError("backtest_not_found")
            return {"comparable": True, "rows": [{"backtest_id": "baseline"}]}

    monkeypatch.setattr(
        quant_research_router,
        "_experiment_comparison_service",
        lambda: FakeComparisonService(),
    )

    response = asyncio.run(
        compare_backtests(BacktestCompareRequest(backtest_ids=["baseline", "combined"]), {"id": "user-1"})
    )
    assert response["success"] is True
    assert response["data"]["rows"][0]["backtest_id"] == "baseline"

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            compare_backtests(BacktestCompareRequest(backtest_ids=["baseline", "missing"]), {"id": "user-1"})
        )
    assert error.value.status_code == 404
    assert error.value.detail == "'backtest_not_found'"


def test_create_backtest_conflict_returns_active_backtest_id(monkeypatch):
    class FakeBacktestService:
        async def create_task(self, _research_run_id):
            raise BacktestTaskAlreadyActiveError("run-1")

        async def list_for_research_run(self, research_run_id):
            assert research_run_id == "run-1"
            return [
                {"backtest_id": "finished", "status": "succeeded"},
                {"backtest_id": "active", "status": "running"},
            ]

    service = FakeBacktestService()
    monkeypatch.setattr(quant_research_router, "_backtest_service", lambda: service)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            create_backtest(
                BacktestRunRequest(research_run_id="run-1"), {"id": "user-1"}
            )
        )

    assert error.value.status_code == 409
    assert error.value.detail == {
        "message": "该研究运行的回测正在执行",
        "research_run_id": "run-1",
        "backtest_id": "active",
    }


def test_snapshot_endpoints_read_ranked_data_with_a_hard_limit(monkeypatch):
    class FakeRepository:
        async def list_snapshot_dates(self, strategy_version, data_version):
            assert (strategy_version, data_version) == ("strategy-v1", "data-v1")
            return [date(2024, 1, 31)]

        async def get_ranked_snapshot(self, strategy_version, data_version, signal_date, limit=None):
            assert (strategy_version, data_version, signal_date) == ("strategy-v1", "data-v1", date(2024, 1, 31))
            assert limit == 100
            return [{"rank": index, "symbol": f"{index:06d}"} for index in range(1, 102)]

    monkeypatch.setattr("app.routers.quant_research._snapshot_repository", lambda: FakeRepository())

    dates = asyncio.run(get_snapshot_dates("strategy-v1", "data-v1", {"id": "user-1"}))
    snapshots = asyncio.run(get_snapshots("strategy-v1", "data-v1", date(2024, 1, 31), {"id": "user-1"}))

    assert dates["data"]["signal_dates"] == [date(2024, 1, 31)]
    assert len(snapshots["data"]["candidates"]) == 100
    assert snapshots["data"]["candidates"][0]["rank"] == 1


def test_preview_reads_snapshot_instead_of_computing(monkeypatch):
    class FakeRepository:
        async def list_runs(self):
            return [
                {
                    "strategy_version": "a_share_defensive_multifactor_v3",
                    "data_version": "2024-01-31",
                    "status": "succeeded",
                    "updated_at": "2024-02-01T00:00:00+00:00",
                }
            ]

        async def get_ranked_snapshot(self, strategy_version, data_version, signal_date, limit=None):
            assert data_version == "2024-01-31"
            assert limit == 30
            return [{"rank": 1, "symbol": "600000"}] * 31

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("预览接口不得现场计算")

    monkeypatch.setattr("app.routers.quant_research._snapshot_repository", lambda: FakeRepository())
    monkeypatch.setattr("app.routers.quant_research.DataSnapshotService.load_snapshot", fail_if_called)

    response = asyncio.run(
        preview_candidates(SnapshotPreviewRequest(signal_date=date(2024, 1, 31)), {"id": "user-1"})
    )

    assert len(response["data"]["candidates"]) == 10
    assert response["data"]["candidates"][0]["rank"] == 1


def test_preview_uses_latest_completed_run_version_that_contains_signal_date(monkeypatch):
    queried_versions = []

    class FakeRepository:
        async def list_runs(self):
            return [
                {
                    "strategy_version": "a_share_defensive_multifactor_v3",
                    "data_version": "2024-03-31",
                    "status": "queued",
                    "updated_at": "2024-04-02T00:00:00+00:00",
                },
                {
                    "strategy_version": "a_share_defensive_multifactor_v3",
                    "data_version": "2024-02-29",
                    "status": "succeeded",
                    "updated_at": "2024-03-01T00:00:00+00:00",
                },
                {
                    "strategy_version": "a_share_defensive_multifactor_v3",
                    "data_version": "2024-03-31",
                    "status": "partial_success",
                    "updated_at": "2024-04-01T00:00:00+00:00",
                },
            ]

        async def get_ranked_snapshot(self, strategy_version, data_version, signal_date, limit=None):
            queried_versions.append(data_version)
            assert limit == 30
            if data_version == "2024-03-31":
                return []
            if data_version == "2024-02-29":
                return [{"rank": 1, "symbol": "600000"}]
            raise AssertionError("不得读取排队运行的数据版本")

    monkeypatch.setattr("app.routers.quant_research._snapshot_repository", lambda: FakeRepository())

    response = asyncio.run(
        preview_candidates(SnapshotPreviewRequest(signal_date=date(2024, 1, 31)), {"id": "user-1"})
    )

    assert response["data"]["candidates"] == [{"rank": 1, "symbol": "600000"}]
    assert queried_versions == ["2024-03-31", "2024-02-29"]


def test_snapshot_queries_return_404_when_the_date_is_not_built(monkeypatch):
    class EmptyRepository:
        async def list_runs(self):
            return [
                {
                    "strategy_version": "a_share_quality_value_momentum_v1",
                    "data_version": "2024-01-31",
                    "status": "succeeded",
                    "updated_at": "2024-02-01T00:00:00+00:00",
                }
            ]

        async def get_ranked_snapshot(self, *args, limit=None):
            return []

    monkeypatch.setattr("app.routers.quant_research._snapshot_repository", lambda: EmptyRepository())

    with pytest.raises(HTTPException, match="该日期尚未构建因子快照") as preview_error:
        asyncio.run(preview_candidates(SnapshotPreviewRequest(signal_date=date(2024, 1, 31)), {"id": "user-1"}))
    with pytest.raises(HTTPException, match="该日期尚未构建因子快照") as snapshot_error:
        asyncio.run(get_snapshots("strategy-v1", "data-v1", date(2024, 1, 31), {"id": "user-1"}))

    assert preview_error.value.status_code == 404
    assert snapshot_error.value.status_code == 404


def test_router_does_not_expose_legacy_two_step_research_sync_endpoints():
    paths = {route.path for route in router.routes}

    assert "/quant-research/historical-quotes/sync" not in paths
    assert "/quant-research/historical-valuations/sync" not in paths
    assert not any("/quant-research/sync-tasks" in path for path in paths)
