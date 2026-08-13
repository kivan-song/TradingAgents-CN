import asyncio
import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.response import ok
from app.models.quant_research import (
    BacktestCompareRequest,
    BacktestComparisonResponse,
    BacktestRunListResponse,
    BacktestRunResponse,
    ResearchRunRequest,
    SnapshotPreviewRequest,
)
from app.routers.auth_db import get_current_user
from app.services.quant_research.data_snapshot_service import DataSnapshotService
from app.services.quant_research.backtest_run_service import (
    BacktestAlreadyRunningError,
    BacktestRunService,
    BacktestTaskAlreadyActiveError,
)
from app.services.quant_research.experiment_comparison_service import (
    ExperimentComparisonService,
)
from app.services.quant_research.research_run_service import (
    ResearchRunService,
    _MongoResearchRunRepository,
)
from app.services.quant_research.research_service import ResearchService
from app.services.quant_research.strategy_registry import StrategyRegistry
from app.services.quant_research.sync_task_service import ResearchSyncTaskService
from app.services.quant_research.historical_financial_sync_service import HistoricalFinancialSyncService


router = APIRouter(prefix="/quant-research", tags=["quant-research"])
_DEFAULT_STRATEGY_VERSION = "a_share_defensive_multifactor_v3"
_historical_financial_jobs: dict[str, asyncio.Task] = {}
_research_run_jobs: dict[str, asyncio.Task] = {}
_backtest_jobs: dict[str, asyncio.Task] = {}
logger = logging.getLogger(__name__)


class HistoricalFinancialSyncRequest(BaseModel):
    """指定研究区间并回填其可用的季度财务报告。"""

    start_date: date
    end_date: date
    symbols: list[str] | None = Field(default=None, max_length=6000)


class BacktestRunRequest(BaseModel):
    research_run_id: str = Field(min_length=1)


def _backtest_service() -> BacktestRunService:
    from app.core.database import get_mongo_db

    return BacktestRunService(get_mongo_db())


def _experiment_comparison_service() -> ExperimentComparisonService:
    from app.core.database import get_mongo_db

    return ExperimentComparisonService(get_mongo_db())


def _start_backtest_job(backtest_id: str) -> None:
    async def run_job() -> None:
        try:
            await _backtest_service().execute(backtest_id)
        except Exception:
            logger.exception("策略研究回测后台任务异常: %s", backtest_id)
        finally:
            _backtest_jobs.pop(backtest_id, None)

    _backtest_jobs[backtest_id] = asyncio.create_task(run_job())


async def _research_symbols(symbols: list[str] | None) -> list[str]:
    if symbols:
        return sorted({str(symbol).split(".")[0].zfill(6) for symbol in symbols})
    from app.core.database import get_mongo_db

    cursor = get_mongo_db()["stock_basic_info"].find(
        {"$or": [{"market_info.market": "CN"}, {"category": "stock_cn"}]},
        {"_id": 0, "code": 1, "symbol": 1},
    )
    return sorted(
        {
            str(row.get("code") or row.get("symbol")).split(".")[0].zfill(6)
            async for row in cursor
            if row.get("code") or row.get("symbol")
        }
    )


def _start_historical_financial_job(task_id: str) -> None:
    existing = _historical_financial_jobs.get(task_id)
    if existing and not existing.done():
        return
    job = asyncio.create_task(HistoricalFinancialSyncService().run(task_id))
    _historical_financial_jobs[task_id] = job
    job.add_done_callback(lambda _job: _historical_financial_jobs.pop(task_id, None))


def _start_research_run_job(run_id: str) -> None:
    existing = _research_run_jobs.get(run_id)
    if existing and not existing.done():
        return

    async def run() -> None:
        try:
            await ResearchRunService().resume(run_id)
        except Exception:
            logger.exception("后台恢复策略研究失败: %s", run_id)

    job = asyncio.create_task(run())
    _research_run_jobs[run_id] = job
    job.add_done_callback(lambda _job: _research_run_jobs.pop(run_id, None))


def _snapshot_repository() -> _MongoResearchRunRepository:
    """返回与批量研究写入日期格式一致的只读快照仓储。"""

    from app.core.database import get_mongo_db

    return _MongoResearchRunRepository(get_mongo_db())


def _not_built_error() -> HTTPException:
    return HTTPException(status_code=404, detail="该日期尚未构建因子快照")


async def _read_snapshot(
    strategy_version: str,
    data_version: str,
    signal_date: date,
    limit: int | None = None,
    repository: _MongoResearchRunRepository | None = None,
) -> list[dict[str, Any]]:
    repository = repository or _snapshot_repository()
    candidates = await repository.get_ranked_snapshot(
        strategy_version, data_version, signal_date, limit=limit
    )
    if not candidates:
        raise _not_built_error()
    return candidates


async def _read_default_preview_snapshot(signal_date: date) -> list[dict[str, Any]]:
    """从已完成运行中选择最新且确实包含该信号日的快照版本。"""

    repository = _snapshot_repository()
    completed_statuses = {"succeeded", "partial_success"}
    runs = await repository.list_runs()
    eligible_runs = [
        run
        for run in runs
        if run.get("strategy_version") == _DEFAULT_STRATEGY_VERSION
        and run.get("research_source", "tushare") == "tushare"
        and str(run.get("status")) in completed_statuses
        and run.get("data_version")
    ]
    eligible_runs.sort(
        key=lambda run: (str(run.get("updated_at") or ""), str(run["data_version"])),
        reverse=True,
    )
    for run in eligible_runs:
        candidates = await repository.get_ranked_snapshot(
            _DEFAULT_STRATEGY_VERSION, run["data_version"], signal_date, limit=30
        )
        if candidates:
            return candidates
    raise _not_built_error()


@router.get("/strategy")
async def get_strategy(user: dict = Depends(get_current_user)):
    return ok(StrategyRegistry().get(_DEFAULT_STRATEGY_VERSION))


@router.get("/strategies")
async def list_strategies(user: dict = Depends(get_current_user)):
    return ok(StrategyRegistry().list())


@router.get("/data-status")
async def get_data_status(user: dict = Depends(get_current_user)):
    return ok(await DataSnapshotService().get_data_status())


@router.post("/historical-financial-sync")
async def start_historical_financial_sync(
    request: HistoricalFinancialSyncRequest, user: dict = Depends(get_current_user)
):
    if request.end_date < request.start_date:
        raise HTTPException(status_code=422, detail="结束日期不能早于开始日期")
    symbols = await _research_symbols(request.symbols)
    if not symbols:
        raise HTTPException(status_code=422, detail="没有可同步的 A 股股票")
    task = await ResearchSyncTaskService().create_task(
        "historical_financials",
        str(user["id"]),
        request.start_date.isoformat(),
        request.end_date.isoformat(),
        metadata={
            "symbols": symbols,
            "next_symbol_index": 0,
            "saved_records": 0,
            "failed_symbols": [],
            "financial_start_period": f"{request.start_date.year}0101",
        },
    )
    _start_historical_financial_job(task["id"])
    return ok(task)


@router.get("/historical-financial-sync/{task_id}")
async def get_historical_financial_sync(
    task_id: str, user: dict = Depends(get_current_user)
):
    task = await ResearchSyncTaskService().get_task(task_id, str(user["id"]))
    if task is None or task.get("kind") != "historical_financials":
        raise HTTPException(status_code=404, detail="历史财务同步任务不存在")
    return ok(task)


@router.post("/historical-financial-sync/{task_id}/resume")
async def resume_historical_financial_sync(
    task_id: str, user: dict = Depends(get_current_user)
):
    task = await ResearchSyncTaskService().get_task(task_id, str(user["id"]))
    if task is None or task.get("kind") != "historical_financials":
        raise HTTPException(status_code=404, detail="历史财务同步任务不存在")
    if task["status"] == "completed":
        return ok(task)
    _start_historical_financial_job(task_id)
    return ok(task)


@router.post("/candidate-preview")
async def preview_candidates(
    request: SnapshotPreviewRequest, user: dict = Depends(get_current_user)
):
    candidates = await _read_default_preview_snapshot(request.signal_date)
    return ok(
        {
            "signal_date": request.signal_date.isoformat(),
            "candidates": candidates[: StrategyRegistry().get(_DEFAULT_STRATEGY_VERSION)["top_n"]],
        }
    )


@router.post("/research-runs")
async def create_research_run(
    request: ResearchRunRequest, user: dict = Depends(get_current_user)
):
    return ok(await ResearchRunService().submit(request))


@router.get("/research-runs")
async def list_research_runs(user: dict = Depends(get_current_user)):
    return ok(await ResearchRunService().list_runs())


@router.get("/research-runs/{run_id}")
async def get_research_run(run_id: str, user: dict = Depends(get_current_user)):
    run = await ResearchRunService().get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="研究运行不存在")
    return ok(run)


@router.post("/research-runs/{run_id}/resume")
async def resume_research_run(run_id: str, user: dict = Depends(get_current_user)):
    try:
        if run_id in _research_run_jobs and not _research_run_jobs[run_id].done():
            run = await ResearchRunService().get(run_id)
            return ok(run)
        run = await ResearchRunService().prepare_resume(run_id)
        _start_research_run_job(run_id)
        return ok(run)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="研究运行不存在") from error


@router.post("/research-runs/{run_id}/cancel")
async def cancel_research_run(run_id: str, user: dict = Depends(get_current_user)):
    try:
        return ok(await ResearchRunService().cancel(run_id))
    except KeyError as error:
        raise HTTPException(status_code=404, detail="研究运行不存在") from error


@router.post("/backtests", response_model=BacktestRunResponse)
async def create_backtest(
    request: BacktestRunRequest, user: dict = Depends(get_current_user)
):
    service = _backtest_service()
    try:
        task = await service.create_task(request.research_run_id)
        _start_backtest_job(task["backtest_id"])
        return ok(task)
    except (BacktestTaskAlreadyActiveError, BacktestAlreadyRunningError) as error:
        detail = {
            "message": "该研究运行的回测正在执行",
            "research_run_id": request.research_run_id,
        }
        list_for_research_run = getattr(service, "list_for_research_run", None)
        if callable(list_for_research_run):
            tasks = await list_for_research_run(request.research_run_id)
            active_task = next(
                (task for task in tasks if task.get("status") in {"queued", "running"}),
                None,
            )
            if active_task and active_task.get("backtest_id"):
                detail["backtest_id"] = active_task["backtest_id"]
        raise HTTPException(
            status_code=409,
            detail=detail,
        ) from error
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get(
    "/research-runs/{run_id}/backtests", response_model=BacktestRunListResponse
)
async def list_backtests_for_research_run(
    run_id: str, user: dict = Depends(get_current_user)
):
    return ok(await _backtest_service().list_for_research_run(run_id))


@router.get("/backtests/{backtest_id}", response_model=BacktestRunResponse)
async def get_backtest(backtest_id: str, user: dict = Depends(get_current_user)):
    result = await _backtest_service().get(backtest_id)
    if result is None:
        raise HTTPException(status_code=404, detail="回测结果不存在")
    return ok(result)


@router.post("/backtests/compare", response_model=BacktestComparisonResponse)
async def compare_backtests(
    request: BacktestCompareRequest, user: dict = Depends(get_current_user)
):
    try:
        return ok(await _experiment_comparison_service().compare(request.backtest_ids))
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/snapshot-dates")
async def get_snapshot_dates(
    strategy_version: str = Query(...),
    data_version: str = Query(...),
    user: dict = Depends(get_current_user),
):
    dates = await _snapshot_repository().list_snapshot_dates(
        strategy_version, data_version
    )
    return ok({"signal_dates": dates})


@router.get("/snapshots")
async def get_snapshots(
    strategy_version: str = Query(...),
    data_version: str = Query(...),
    signal_date: date = Query(...),
    user: dict = Depends(get_current_user),
):
    candidates = await _read_snapshot(
        strategy_version, data_version, signal_date, limit=100
    )
    return ok(
        {
            "strategy_version": strategy_version,
            "data_version": data_version,
            "signal_date": signal_date,
            "candidates": candidates[:100],
        }
    )
