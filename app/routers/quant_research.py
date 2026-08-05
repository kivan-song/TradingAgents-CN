from fastapi import APIRouter, Depends

from app.core.response import ok
from app.models.quant_research import SnapshotPreviewRequest
from app.routers.auth_db import get_current_user
from app.services.quant_research.data_snapshot_service import DataSnapshotService
from app.services.quant_research.research_service import ResearchService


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
