from fastapi import APIRouter, BackgroundTasks, Depends

from app.core.response import ok
from app.models.quant_research import (
    HistoricalQuoteSyncRequest,
    HistoricalValuationSyncRequest,
    SnapshotPreviewRequest,
)
from app.routers.auth_db import get_current_user
from app.services.quant_research.data_snapshot_service import DataSnapshotService
from app.services.quant_research.historical_quote_sync_service import HistoricalQuoteSyncService
from app.services.quant_research.research_service import ResearchService
from app.services.quant_research.valuation_sync_service import ValuationSyncService

router = APIRouter(prefix="/quant-research", tags=["quant-research"])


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
    return ok(await ResearchService().preview_candidates(request.signal_date))


@router.post("/historical-valuations/sync")
async def start_historical_valuation_sync(
    request: HistoricalValuationSyncRequest,
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
):
    background_tasks.add_task(
        ValuationSyncService().sync,
        request.start_date.isoformat(),
        request.end_date.isoformat(),
    )
    return ok(
        {
            "status": "started",
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
        }
    )


@router.post("/historical-quotes/sync")
async def start_historical_quote_sync(
    request: HistoricalQuoteSyncRequest,
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
):
    background_tasks.add_task(
        HistoricalQuoteSyncService().sync,
        request.start_date.isoformat(),
        request.end_date.isoformat(),
    )
    return ok(
        {
            "status": "started",
            "data_source": "tushare",
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
        }
    )
