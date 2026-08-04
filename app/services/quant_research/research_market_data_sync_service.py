from datetime import date


class ResearchMarketDataSyncService:
    """Coordinates the validated research-market-data synchronization workflow."""

    STATE_COLLECTION = "research_market_data_sync_state"

    def __init__(self, database=None):
        self.database = database

    @staticmethod
    def default_state() -> dict:
        return {
            "initialized": False,
            "last_successful_trade_date": None,
            "last_validation_at": None,
            "failure_summary": None,
        }

    async def get_state(self) -> dict:
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        state = await database[self.STATE_COLLECTION].find_one({"_id": "research_market_data"})
        if state is None:
            return self.default_state()
        state.pop("_id", None)
        return {**self.default_state(), **state}

    async def save_state(self, state: dict) -> None:
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        await database[self.STATE_COLLECTION].update_one(
            {"_id": "research_market_data"}, {"$set": state}, upsert=True
        )

    @staticmethod
    def build_pending_dates(last_successful_day: str | None, newer_trading_days: list[str]) -> list[str]:
        """Recheck the last successful trading day before applying newer days."""
        return ([last_successful_day] if last_successful_day else []) + newer_trading_days

    @staticmethod
    def initialization_range(latest_trading_day: str) -> tuple[str, str]:
        latest = date.fromisoformat(latest_trading_day)
        try:
            start = latest.replace(year=latest.year - 5)
        except ValueError:
            start = latest.replace(year=latest.year - 5, day=28)
        return start.isoformat(), latest.isoformat()
