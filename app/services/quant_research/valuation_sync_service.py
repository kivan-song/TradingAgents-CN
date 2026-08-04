import asyncio
from collections.abc import Iterable
from typing import Any, Awaitable, Callable


class ValuationSyncService:
    """Synchronize point-in-time Tushare PE/PB into stored daily quotes."""

    def __init__(
        self,
        database=None,
        fetch_daily_basic: Callable[[str], Awaitable[Iterable[dict[str, Any]]]] | None = None,
    ):
        self.database = database
        self.fetch_daily_basic = fetch_daily_basic or self._fetch_tushare_daily_basic

    async def sync(
        self,
        start_date: str,
        end_date: str,
        progress_callback: Callable[[int, int, str], Awaitable[None]] | None = None,
    ) -> dict[str, int]:
        """Backfill PE/PB only for dates already present in daily quote history."""
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        quotes = database["stock_daily_quotes"]
        trading_days = await self.get_trading_days(start_date, end_date, quotes)
        if not trading_days:
            if progress_callback:
                await progress_callback(0, 0, "未找到历史日线，请先完成日线同步")
            return {"trading_days": 0, "valuation_records": 0, "updated_quotes": 0}
        valuation_records = 0
        updated_quotes = 0
        for index, trade_date in enumerate(trading_days, start=1):
            records = self.build_valuation_records(
                trade_date, await self.fetch_daily_basic(trade_date)
            )
            valuation_records += len(records)
            if not records:
                if progress_callback:
                    await progress_callback(
                        index,
                        len(trading_days),
                        f"已检查 {index}/{len(trading_days)} 个交易日的 PE/PB",
                    )
                continue

            from pymongo import UpdateMany

            operations = [
                UpdateMany(
                    {
                        "symbol": record["symbol"],
                        "trade_date": record["trade_date"],
                        "period": "daily",
                    },
                    {"$set": {"pe": record["pe"], "pb": record["pb"]}},
                )
                for record in records
            ]
            write_result = await quotes.bulk_write(operations, ordered=False)
            updated_quotes += write_result.modified_count
            if progress_callback:
                await progress_callback(
                    index,
                    len(trading_days),
                    f"已回填 {index}/{len(trading_days)} 个交易日的 PE/PB",
                )

        return {
            "trading_days": len(trading_days),
            "valuation_records": valuation_records,
            "updated_quotes": updated_quotes,
        }

    async def get_trading_days(self, start_date: str, end_date: str, quotes=None) -> list[str]:
        if quotes is None:
            database = self.database
            if database is None:
                from app.core.database import get_mongo_db

                database = get_mongo_db()
            quotes = database["stock_daily_quotes"]
        return sorted(
            await quotes.distinct(
                "trade_date",
                {"period": "daily", "trade_date": {"$gte": start_date, "$lte": end_date}},
            )
        )

    @staticmethod
    def build_valuation_records(
        trade_date: str, rows: Iterable[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for row in rows:
            pe = ValuationSyncService._positive_number(row.get("pe"))
            pb = ValuationSyncService._positive_number(row.get("pb"))
            if pe is None or pb is None:
                continue
            symbol = str(row.get("ts_code") or row.get("symbol") or "").split(".")[0]
            if not symbol:
                continue
            records.append(
                {
                    "symbol": symbol.zfill(6),
                    "trade_date": ValuationSyncService._normalize_trade_date(trade_date),
                    "pe": pe,
                    "pb": pb,
                }
            )
        return records

    @staticmethod
    async def _fetch_tushare_daily_basic(trade_date: str) -> list[dict[str, Any]]:
        from tradingagents.dataflows.providers.china.tushare import get_tushare_provider

        provider = get_tushare_provider()
        if provider.api is None:
            raise RuntimeError("Tushare daily_basic is unavailable")
        compact_date = trade_date.replace("-", "")
        dataframe = await asyncio.to_thread(
            provider.api.daily_basic,
            trade_date=compact_date,
            fields="ts_code,pe,pb",
        )
        return [] if dataframe is None else dataframe.to_dict("records")

    @staticmethod
    def _positive_number(value: Any) -> float | None:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number > 0 else None

    @staticmethod
    def _normalize_trade_date(value: str) -> str:
        return f"{value[:4]}-{value[4:6]}-{value[6:]}" if len(value) == 8 else value
