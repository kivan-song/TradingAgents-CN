"""策略研究历史财务数据同步，并在每只股票完成后持久化游标。"""

from __future__ import annotations

import logging
import inspect
import asyncio

from app.core.rate_limiter import RateLimiter

from app.services.financial_data_service import get_financial_data_service
from app.services.quant_research.sync_task_service import ResearchSyncTaskService


logger = logging.getLogger(__name__)


class HistoricalFinancialSyncService:
    """使用 Tushare 补齐研究区间内已公告的季度财务数据。"""

    def __init__(
        self,
        *,
        task_service=None,
        provider=None,
        financial_service=None,
        concurrency: int = 8,
        requests_per_minute: int = 160,
        symbol_timeout_seconds: float = 120,
    ):
        self.task_service = task_service or ResearchSyncTaskService()
        self.provider = provider
        self.financial_service = financial_service
        self.concurrency = concurrency
        self.request_limiter = RateLimiter(
            max_calls=requests_per_minute, time_window=60, name="研究历史财务回填"
        )
        self.symbol_timeout_seconds = symbol_timeout_seconds

    async def run(self, task_id: str) -> dict | None:
        task = await self.task_service.get_task_by_id(task_id)
        if task is None:
            raise KeyError(f"历史财务同步任务不存在: {task_id}")

        if self.provider is None:
            from tradingagents.dataflows.providers.china.tushare import get_tushare_provider

            self.provider = get_tushare_provider()
        if self.financial_service is None:
            self.financial_service = await get_financial_data_service()

        metadata = dict(task.get("metadata") or {})
        symbols = list(metadata.get("symbols") or [])
        next_index = max(0, int(metadata.get("next_symbol_index") or 0))
        saved_records = int(metadata.get("saved_records") or 0)
        failed_symbols = list(metadata.get("failed_symbols") or [])
        # 首个信号日也需要读取当年一季度已公告的报告，故从该自然年年初回填。
        start_period = metadata.get("financial_start_period") or f"{str(task['start_date'])[:4]}0101"
        start_period = str(start_period).replace("-", "")
        end_period = str(task["end_date"]).replace("-", "")

        await self.task_service.start_task(task_id)
        for batch_start in range(next_index, len(symbols), self.concurrency):
            batch = symbols[batch_start : batch_start + self.concurrency]
            results = await asyncio.gather(
                *(self._sync_symbol(symbol, start_period, end_period) for symbol in batch)
            )
            for symbol, saved, error in results:
                saved_records += saved
                if error:
                    failed_symbols.append({"symbol": symbol, "error": error})

            metadata = {
                **metadata,
                "next_symbol_index": batch_start + len(batch),
                "saved_records": saved_records,
                "failed_symbols": failed_symbols[-100:],
            }
            await self.task_service.update_progress(
                task_id,
                batch_start + len(batch),
                len(symbols),
                f"已同步 {batch_start + len(batch)}/{len(symbols)} 只股票，写入 {saved_records} 条财务报告",
                metadata=metadata,
            )

        return await self.task_service.complete_task(
            task_id,
            f"历史财务同步完成：处理 {len(symbols)} 只股票，写入 {saved_records} 条财务报告"
            + (f"，{len(failed_symbols)} 只股票失败" if failed_symbols else ""),
        )

    async def _sync_symbol(self, symbol: str, start_period: str, end_period: str):
        try:
            getter = self.provider.get_financial_data_by_period
            kwargs = {}
            if "request_limiter" in inspect.signature(getter).parameters:
                kwargs["request_limiter"] = self.request_limiter
            records = await asyncio.wait_for(
                getter(symbol, start_period, end_period, **kwargs),
                timeout=self.symbol_timeout_seconds,
            )
            if not records:
                return symbol, 0, None
            saved = await self.financial_service.save_financial_data(
                symbol, records, "tushare", report_type="quarterly"
            )
            return symbol, saved, None
        except Exception as error:  # 单只股票失败不阻塞全量回填
            logger.warning("历史财务同步失败 %s: %s", symbol, error)
            return symbol, 0, str(error)
