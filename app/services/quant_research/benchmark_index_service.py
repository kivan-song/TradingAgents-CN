"""沪深 300 基准指数日线的同步与完整性校验。"""

import asyncio
import hashlib
import json
import math
from collections.abc import Awaitable, Callable, Iterable
from datetime import date, datetime, timezone
from typing import Any

from pymongo import UpdateOne


DEFAULT_INDEX_CODE = "000300.SH"
BENCHMARK_COLLECTION = "quant_research_benchmark_quotes"


class BenchmarkIndexService:
    """维护可复现回测所需的版本化基准指数日线。"""

    def __init__(
        self,
        database=None,
        fetch_index_quotes: Callable[[str, str, str], Awaitable[Iterable[dict[str, Any]]]] | None = None,
        fetch_trading_days: Callable[[str, str, str], Awaitable[Iterable[str | date | datetime]]] | None = None,
    ):
        self.database = database
        self.fetch_index_quotes = fetch_index_quotes or self._fetch_tushare_index_quotes
        self.fetch_trading_days = fetch_trading_days or self._fetch_tushare_trading_days

    async def sync(
        self,
        start_date: str | date | datetime,
        end_date: str | date | datetime,
        index_code: str = DEFAULT_INDEX_CODE,
    ) -> dict[str, Any]:
        """同步指定区间的指数日线，并返回不含更新时间的稳定版本摘要。"""
        start = self._normalize_trade_date(start_date)
        end = self._normalize_trade_date(end_date)
        code = self._normalize_index_code(index_code)
        records = self._normalize_records(await self.fetch_index_quotes(start, end, code), code)
        if records:
            now = datetime.now(timezone.utc)
            operations = [
                UpdateOne(
                    {"index_code": code, "trade_date": record["trade_date"]},
                    {"$set": {**record, "updated_at": now}},
                    upsert=True,
                )
                for record in records
            ]
            await self._collection().bulk_write(operations, ordered=False)
        return self._version_summary(code, records)

    async def load_verified(
        self,
        start_date: str | date | datetime,
        end_date: str | date | datetime,
        index_code: str = DEFAULT_INDEX_CODE,
    ) -> list[dict[str, Any]]:
        """返回完整交易日覆盖的基准日线；不以个股数据填补基准缺口。"""
        start = self._normalize_trade_date(start_date)
        end = self._normalize_trade_date(end_date)
        code = self._normalize_index_code(index_code)
        expected_days = {
            self._normalize_trade_date(trade_date)
            for trade_date in await self.fetch_trading_days(start, end, code)
        }
        documents = await self._collection().find(
            {"index_code": code, "trade_date": {"$gte": start, "$lte": end}},
            {"_id": 0, "index_code": 1, "trade_date": 1, "close": 1},
        ).sort("trade_date", 1).to_list(None)
        quotes_by_day = {
            document.get("trade_date"): document
            for document in documents
            if self._valid_close(document.get("close")) is not None
        }
        if expected_days != set(quotes_by_day):
            raise ValueError(f"benchmark_data_incomplete:{code}")
        return [
            {
                "index_code": code,
                "trade_date": trade_date,
                "close": self._valid_close(quotes_by_day[trade_date]["close"]),
            }
            for trade_date in sorted(expected_days)
        ]

    def _collection(self):
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        return database[BENCHMARK_COLLECTION]

    @classmethod
    def _normalize_records(cls, rows: Iterable[dict[str, Any]], index_code: str) -> list[dict[str, Any]]:
        records_by_day: dict[str, dict[str, Any]] = {}
        for row in rows or []:
            trade_date = row.get("trade_date") or row.get("date")
            close = cls._valid_close(row.get("close"))
            if trade_date is None or close is None:
                continue
            normalized_date = cls._normalize_trade_date(trade_date)
            records_by_day[normalized_date] = {
                "index_code": index_code,
                "trade_date": normalized_date,
                "close": close,
                "source": str(row.get("source") or "tushare"),
            }
        return [records_by_day[trade_date] for trade_date in sorted(records_by_day)]

    @staticmethod
    def _valid_close(value: Any) -> float | None:
        try:
            close = float(value)
        except (TypeError, ValueError):
            return None
        return close if math.isfinite(close) and close > 0 else None

    @staticmethod
    def _normalize_index_code(index_code: str) -> str:
        code = str(index_code or "").strip().upper()
        if not code:
            raise ValueError("benchmark_index_code_required")
        return code

    @staticmethod
    def _normalize_trade_date(value: str | date | datetime) -> str:
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        text = str(value).strip()
        if len(text) == 8 and text.isdigit():
            return f"{text[:4]}-{text[4:6]}-{text[6:]}"
        try:
            return date.fromisoformat(text[:10]).isoformat()
        except ValueError as error:
            raise ValueError(f"benchmark_invalid_trade_date:{value}") from error

    @staticmethod
    def _version_summary(index_code: str, records: list[dict[str, Any]]) -> dict[str, Any]:
        content = [
            {
                "index_code": record["index_code"],
                "trade_date": record["trade_date"],
                "close": record["close"],
                "source": record["source"],
            }
            for record in records
        ]
        encoded = json.dumps(content, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return {
            "index_code": index_code,
            "first_trade_date": records[0]["trade_date"] if records else None,
            "last_trade_date": records[-1]["trade_date"] if records else None,
            "record_count": len(records),
            "content_hash": hashlib.sha256(encoded).hexdigest(),
        }

    @staticmethod
    async def _fetch_tushare_index_quotes(start_date: str, end_date: str, index_code: str) -> list[dict[str, Any]]:
        try:
            provider = await BenchmarkIndexService._tushare_provider(index_code)
            dataframe = await asyncio.to_thread(
                provider.api.index_daily,
                ts_code=index_code,
                start_date=start_date.replace("-", ""),
                end_date=end_date.replace("-", ""),
                fields="ts_code,trade_date,close",
            )
        except Exception as error:
            raise RuntimeError(f"benchmark_data_fetch_failed:{index_code}") from error
        return [] if dataframe is None else dataframe.to_dict("records")

    @staticmethod
    async def _fetch_tushare_trading_days(start_date: str, end_date: str, index_code: str) -> list[str]:
        try:
            provider = await BenchmarkIndexService._tushare_provider(index_code)
            dataframe = await asyncio.to_thread(
                provider.api.trade_cal,
                exchange="SSE",
                start_date=start_date.replace("-", ""),
                end_date=end_date.replace("-", ""),
                is_open="1",
                fields="cal_date",
            )
        except Exception as error:
            raise RuntimeError(f"benchmark_trading_calendar_unavailable:{index_code}") from error
        return [] if dataframe is None else dataframe["cal_date"].tolist()

    @staticmethod
    async def _tushare_provider(index_code: str):
        from tradingagents.dataflows.providers.china.tushare import get_tushare_provider

        provider = get_tushare_provider()
        if provider.api is None and not await provider.connect():
            raise RuntimeError(f"benchmark_data_fetch_failed:{index_code}")
        if provider.api is None:
            raise RuntimeError(f"benchmark_data_fetch_failed:{index_code}")
        return provider
