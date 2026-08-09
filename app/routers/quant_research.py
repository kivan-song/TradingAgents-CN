from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.response import ok
from app.models.quant_research import ResearchRunRequest, SnapshotPreviewRequest
from app.routers.auth_db import get_current_user
from app.services.quant_research.data_snapshot_service import DataSnapshotService
from app.services.quant_research.research_run_service import (
    ResearchRunService,
    _MongoResearchRunRepository,
)
from app.services.quant_research.research_service import ResearchService


router = APIRouter(prefix="/quant-research", tags=["quant-research"])
_DEFAULT_STRATEGY_VERSION = "a_share_quality_value_momentum_v1"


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
    return ok(ResearchService().get_default_strategy())


@router.get("/data-status")
async def get_data_status(user: dict = Depends(get_current_user)):
    return ok(await DataSnapshotService().get_data_status())


@router.post("/candidate-preview")
async def preview_candidates(
    request: SnapshotPreviewRequest, user: dict = Depends(get_current_user)
):
    candidates = await _read_default_preview_snapshot(request.signal_date)
    return ok(
        {
            "signal_date": request.signal_date.isoformat(),
            "candidates": candidates[: ResearchService.get_default_strategy()["top_n"]],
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
        return ok(await ResearchRunService().resume(run_id))
    except KeyError as error:
        raise HTTPException(status_code=404, detail="研究运行不存在") from error


@router.post("/research-runs/{run_id}/cancel")
async def cancel_research_run(run_id: str, user: dict = Depends(get_current_user)):
    try:
        return ok(await ResearchRunService().cancel(run_id))
    except KeyError as error:
        raise HTTPException(status_code=404, detail="研究运行不存在") from error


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
