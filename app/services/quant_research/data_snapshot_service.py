from datetime import date
from typing import Any, Iterable


class DataSnapshotService:
    def __init__(self, database=None):
        self.database = database

    async def get_data_status(self) -> dict[str, Any]:
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()

        quotes = database["stock_daily_quotes"]
        financials = database["stock_financial_data"]
        latest_quote = await quotes.find({}, {"trade_date": 1, "_id": 0}).sort(
            "trade_date", -1
        ).limit(1).to_list(1)
        latest_financial = await financials.find({}, {"ann_date": 1, "_id": 0}).sort(
            "ann_date", -1
        ).limit(1).to_list(1)
        daily_quotes_count = await quotes.count_documents({})
        financial_records_count = await financials.count_documents({})

        return {
            "daily_quotes_count": daily_quotes_count,
            "financial_records_count": financial_records_count,
            "latest_daily_quote_date": latest_quote[0].get("trade_date") if latest_quote else None,
            "latest_financial_announcement_date": (
                latest_financial[0].get("ann_date") if latest_financial else None
            ),
            "ready": bool(daily_quotes_count and financial_records_count),
        }

    def build_snapshot_securities(
        self, securities: Iterable[dict[str, Any]], signal_date: date
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        included: list[dict[str, Any]] = []
        exclusions: dict[str, int] = {}

        for security in securities:
            close = security.get("close")
            financial_record = self.select_financial_record(
                security.get("financial_records", []), signal_date
            )
            if close is None or close <= 0 or financial_record is None:
                exclusions["missing_required_data"] = (
                    exclusions.get("missing_required_data", 0) + 1
                )
                continue

            included.append(
                {
                    "code": security["code"],
                    "close": close,
                    "roe": financial_record["roe"],
                }
            )

        return included, exclusions

    @staticmethod
    def select_financial_record(
        records: Iterable[dict[str, Any]], signal_date: date
    ) -> dict[str, Any] | None:
        eligible_records = [
            record
            for record in records
            if date.fromisoformat(record["ann_date"]) <= signal_date
        ]
        if not eligible_records:
            return None
        return max(eligible_records, key=lambda record: record["ann_date"])
