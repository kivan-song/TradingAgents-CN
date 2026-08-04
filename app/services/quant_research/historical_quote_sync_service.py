from collections.abc import Awaitable, Callable


class HistoricalQuoteSyncService:
    """Run the existing Tushare daily-history sync for a selected date range."""

    def __init__(self, get_service=None):
        self.get_service = get_service

    async def sync(
        self,
        start_date: str,
        end_date: str,
        progress_callback: Callable[[int, int, str], Awaitable[None]] | None = None,
    ):
        if self.get_service is None:
            from app.worker.tushare_sync_service import get_tushare_sync_service

            self.get_service = get_tushare_sync_service

        service = await self.get_service()
        return await service.sync_historical_data(
            start_date=start_date,
            end_date=end_date,
            incremental=False,
            period="daily",
            progress_callback=progress_callback,
        )
