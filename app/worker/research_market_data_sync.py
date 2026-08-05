from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.quant_research.research_market_data_sync_service import ResearchMarketDataSyncService
from app.services.scheduler_service import update_job_progress


async def run_research_market_data_sync(*, service=None, latest_trading_day: str | None = None, progress_callback=None, now: datetime | None = None) -> dict:
    """Run one scheduled research data synchronization cycle."""
    service = service or ResearchMarketDataSyncService()
    if latest_trading_day is None:
        now = now or datetime.now(ZoneInfo("Asia/Shanghai"))
        latest_trading_day = (
            (now.date() - timedelta(days=1)).isoformat()
            if now.hour < 18
            else now.date().isoformat()
        )
    trading_days = await service.pending_trading_days(latest_trading_day)
    if not trading_days:
        return {"status": "skipped"}
    results = []
    for index, day in enumerate(trading_days, start=1):
        results.append(await service.run_day(day))
        if progress_callback:
            progress_callback("研究数据同步", index, len(trading_days), day)
        else:
            await update_job_progress(
                "research_market_data_sync",
                round(index * 100 / len(trading_days)),
                message="研究数据同步",
                current_item=day,
                processed_items=index,
                total_items=len(trading_days),
            )
    return {"status": "success", "days": len(results), "results": results}
