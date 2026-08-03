class HistoricalQuoteSyncService:
    """Run the existing Tushare daily-history sync for a selected date range."""

    async def sync(self, start_date: str, end_date: str):
        from app.worker.tushare_sync_service import get_tushare_sync_service

        service = await get_tushare_sync_service()
        return await service.sync_historical_data(
            start_date=start_date,
            end_date=end_date,
            incremental=False,
            period="daily",
        )
