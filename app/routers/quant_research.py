import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.core.database import get_redis_client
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
from app.services.quant_research.sync_task_service import ResearchSyncTaskService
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
    available_days = await ValuationSyncService().get_trading_days(
        request.start_date.isoformat(), request.end_date.isoformat()
    )
    if not available_days:
        raise HTTPException(status_code=409, detail="所选范围没有历史日线，请先完成日线同步")
    task = await ResearchSyncTaskService().create_task(
        "historical_valuations", user["id"], request.start_date.isoformat(), request.end_date.isoformat()
    )
    background_tasks.add_task(
        run_valuation_sync,
        task["id"],
        request.start_date.isoformat(),
        request.end_date.isoformat(),
    )
    return ok({"task_id": task["id"], "kind": task["kind"], "status": task["status"]})


@router.post("/historical-quotes/sync")
async def start_historical_quote_sync(
    request: HistoricalQuoteSyncRequest,
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
):
    task = await ResearchSyncTaskService().create_task(
        "historical_quotes", user["id"], request.start_date.isoformat(), request.end_date.isoformat()
    )
    background_tasks.add_task(
        run_quote_sync,
        task["id"],
        request.start_date.isoformat(),
        request.end_date.isoformat(),
    )
    return ok({"task_id": task["id"], "kind": task["kind"], "status": task["status"]})


async def run_quote_sync(task_id: str, start_date: str, end_date: str) -> None:
    tasks = ResearchSyncTaskService()
    try:
        await tasks.start_task(task_id)
        result = await HistoricalQuoteSyncService().sync(
            start_date,
            end_date,
            lambda done, total, message: tasks.update_progress(task_id, done, total, message),
        )
        if result.get("total_records", 0) == 0:
            await tasks.fail_task(task_id, "历史日线未保存任何记录，请检查数据源或日期范围")
        else:
            await tasks.complete_task(
                task_id,
                f"历史日线同步完成：成功 {result.get('success_count', 0)} 只，保存 {result['total_records']} 条",
            )
    except Exception as error:
        await tasks.fail_task(task_id, str(error))


async def run_valuation_sync(task_id: str, start_date: str, end_date: str) -> None:
    tasks = ResearchSyncTaskService()
    try:
        await tasks.start_task(task_id)
        result = await ValuationSyncService().sync(
            start_date,
            end_date,
            lambda done, total, message: tasks.update_progress(task_id, done, total, message),
        )
        message = (
            "未找到历史日线，请先完成日线同步"
            if result["trading_days"] == 0
            else "PE/PB 回填完成"
        )
        await tasks.complete_task(task_id, message)
    except Exception as error:
        await tasks.fail_task(task_id, str(error))


@router.get("/sync-tasks/recent")
async def get_recent_sync_tasks(user: dict = Depends(get_current_user)):
    return ok(await ResearchSyncTaskService().get_recent_tasks(user["id"]))


@router.get("/sync-tasks/{task_id}")
async def get_sync_task(task_id: str, user: dict = Depends(get_current_user)):
    task = await ResearchSyncTaskService().get_task(task_id, user["id"])
    if task is None:
        raise HTTPException(status_code=404, detail="研究同步任务不存在")
    return ok(task)


async def sync_task_event_generator(task: dict):
    def encode(value: dict) -> str:
        return json.dumps(value, ensure_ascii=False, default=str)

    yield f"event: progress\ndata: {encode(task)}\n\n"
    if task["status"] in {"completed", "failed"}:
        yield f"event: finished\ndata: {encode(task)}\n\n"
        return

    pubsub = get_redis_client().pubsub()
    channel = f"quant_research_sync:{task['id']}"
    await pubsub.subscribe(channel)
    try:
        while True:
            message = await asyncio.wait_for(
                pubsub.get_message(ignore_subscribe_messages=True), timeout=15
            )
            if not message or message.get("type") != "message":
                yield ": heartbeat\n\n"
                continue
            update = json.loads(message["data"])
            yield f"event: progress\ndata: {encode(update)}\n\n"
            if update["status"] in {"completed", "failed"}:
                yield f"event: finished\ndata: {encode(update)}\n\n"
                return
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.close()


@router.get("/sync-tasks/{task_id}/events")
async def stream_sync_task_events(task_id: str, user: dict = Depends(get_current_user)):
    task = await ResearchSyncTaskService().get_task(task_id, user["id"])
    if task is None:
        raise HTTPException(status_code=404, detail="研究同步任务不存在")
    return StreamingResponse(
        sync_task_event_generator(task),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
