import inspect
import math
from datetime import date, datetime, timezone


class ResearchMarketDataSyncService:
    """Coordinates the validated research-market-data synchronization workflow."""

    STATE_COLLECTION = "research_market_data_sync_state"

    def __init__(self, database=None, provider=None, historical_service=None, valuation_service=None, sync_quotes=None, sync_valuations=None, validate_day=None):
        self.database = database
        self.provider = provider
        self.historical_service = historical_service
        self.valuation_service = valuation_service
        self.sync_quotes_callback = sync_quotes
        self.sync_valuations_callback = sync_valuations
        self.validate_day_callback = validate_day
        self.latest_factor_by_symbol: dict[str, float] = {}

    @staticmethod
    def default_state() -> dict:
        return {
            "initialized": False,
            "last_successful_trade_date": None,
            "last_validation_at": None,
            "failure_summary": None,
            "initialization_start_date": None,
            "initialization_target_date": None,
            "initialization_next_end_date": None,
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

    async def pending_trading_days(self, latest_trading_day: str) -> list[str]:
        state = await self.get_state()
        if self.provider is None:
            from tradingagents.dataflows.providers.china.tushare import get_tushare_provider

            self.provider = get_tushare_provider()
        if not state["initialized"]:
            start = state.get("initialization_start_date")
            end = state.get("initialization_next_end_date")
            if start and end is None:
                return []
            if not start:
                start, target = self.initialization_range(latest_trading_day)
                end = target
                state = {
                    **state,
                    "initialized": False,
                    "initialization_start_date": start,
                    "initialization_target_date": target,
                    "initialization_next_end_date": end,
                    "failure_summary": None,
                }
                await self.save_state(state)
            trading_days = await self.provider.get_open_trading_days(start, end)
            return list(reversed(trading_days))
        return await self.provider.get_open_trading_days(
            state["last_successful_trade_date"], latest_trading_day
        )

    async def advance_initialization_cursor(self, next_end_date: str | None) -> None:
        """Record the next oldest date only after the current date is fully valid."""
        state = await self.get_state()
        await self.save_state({
            **state,
            "initialized": False,
            "initialization_next_end_date": next_end_date,
            "failure_summary": None,
        })

    async def complete_initialization(self) -> None:
        """Atomically turn a completed full-history load into incremental mode."""
        state = await self.get_state()
        await self.save_state({
            **state,
            "initialized": True,
            "last_successful_trade_date": state.get("initialization_target_date"),
            "last_validation_at": datetime.now(timezone.utc).isoformat(),
            "failure_summary": None,
            "initialization_start_date": None,
            "initialization_target_date": None,
            "initialization_next_end_date": None,
        })

    async def sync_day(self, trade_date: str) -> None:
        if self.sync_quotes_callback is None or self.sync_valuations_callback is None or self.validate_day_callback is None:
            raise RuntimeError("Research sync stages are not configured")
        await self.sync_quotes_callback(trade_date)
        await self.sync_valuations_callback(trade_date)
        if not self.validate_day_callback(trade_date):
            raise RuntimeError(f"Research data validation failed for {trade_date}")
        state = await self.get_state()
        await self.save_state({
            **state,
            "initialized": True,
            "last_successful_trade_date": trade_date,
        })

    async def sync_symbol_day(self, symbol: str, trade_date: str) -> int:
        if self.provider is None:
            from tradingagents.dataflows.providers.china.tushare import get_tushare_provider

            self.provider = get_tushare_provider()
        if self.historical_service is None:
            from app.services.historical_data_service import get_historical_data_service

            self.historical_service = await get_historical_data_service()
        frame = await self.provider.get_research_daily_data(symbol, trade_date, trade_date)
        if frame is None or frame.empty:
            return 0
        from app.services.historical_data_service import HistoricalDataService

        latest_factor = self.latest_factor_by_symbol.get(symbol)
        if latest_factor is None:
            if hasattr(self.provider, "get_latest_adj_factor"):
                latest_factor = await self.provider.get_latest_adj_factor(symbol)
            else:
                latest_factor = float(frame["adj_factor"].max())
            self.latest_factor_by_symbol[symbol] = float(latest_factor)
        documents = [HistoricalDataService.build_research_daily_document(symbol, row, latest_factor) for row in frame.to_dict("records")]
        return await self.historical_service.save_research_daily_documents(documents)

    async def active_a_share_symbols(self) -> list[str]:
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        cursor = database["stock_basic_info"].find(
            {"$or": [{"market_info.market": "CN"}, {"category": "stock_cn"}]}, {"code": 1, "symbol": 1}
        )
        return [str(row.get("code") or row.get("symbol")).split(".")[0].zfill(6) async for row in cursor if row.get("code") or row.get("symbol")]

    async def load_qfq_reference_factors(self, reference_trade_date: str) -> dict[str, float]:
        """Recover the newest-day factors after an interrupted full initialization."""
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        cursor = database["stock_daily_quotes"].find(
            {
                "trade_date": reference_trade_date,
                "period": "daily",
                "data_source": "tushare",
            },
            {"_id": 0, "symbol": 1, "adj_factor": 1},
        )
        return {
            str(row["symbol"]).split(".")[0].zfill(6): float(row["adj_factor"])
            async for row in cursor
            if row.get("symbol") and row.get("adj_factor") is not None
        }

    async def ensure_qfq_reference_factors(self, trade_date: str, frame) -> None:
        if self.latest_factor_by_symbol:
            return
        state = await self.get_state()
        reference_date = state.get("initialization_target_date")
        if reference_date and reference_date != trade_date:
            self.latest_factor_by_symbol = await self.load_qfq_reference_factors(reference_date)
        if not self.latest_factor_by_symbol:
            # The newest full-market response seeds the qfq reference without a
            # third-party request. This also supports a one-day incremental run.
            self.latest_factor_by_symbol = {
                str(row.get("symbol") or row.get("ts_code") or "").split(".")[0].zfill(6): float(row["adj_factor"])
                for row in frame.to_dict("records")
                if row.get("adj_factor") is not None
            }

    async def sync_quotes_for_day(self, trade_date: str, progress_callback=None) -> int:
        if self.provider is None:
            from tradingagents.dataflows.providers.china.tushare import get_tushare_provider

            self.provider = get_tushare_provider()
        if hasattr(self.provider, "get_research_daily_data_for_trade_date"):
            if self.historical_service is None:
                from app.services.historical_data_service import get_historical_data_service

                self.historical_service = await get_historical_data_service()
            frame = await self.provider.get_research_daily_data_for_trade_date(trade_date)
            if frame is None or frame.empty:
                return 0
            await self.ensure_qfq_reference_factors(trade_date, frame)
            active_symbols = set(await self.active_a_share_symbols())
            from app.services.historical_data_service import HistoricalDataService

            documents = []
            for row in frame.to_dict("records"):
                symbol = str(row.get("symbol") or row.get("ts_code") or "").split(".")[0].zfill(6)
                if symbol not in active_symbols:
                    continue
                documents.append(
                    HistoricalDataService.build_research_daily_document(
                        symbol,
                        row,
                        self.latest_factor_by_symbol.get(symbol, float(row["adj_factor"])),
                    )
                )
            saved = await self.historical_service.save_research_daily_documents(documents)
            if progress_callback:
                result = progress_callback(len(documents), len(documents), trade_date)
                if inspect.isawaitable(result):
                    await result
            return saved

        symbols = await self.active_a_share_symbols()
        saved = 0
        for index, symbol in enumerate(symbols, start=1):
            saved += await self.sync_symbol_day(symbol, trade_date)
            if progress_callback:
                progress_callback(index, len(symbols), symbol)
        return saved

    async def sync_valuations_for_day(self, trade_date: str) -> int:
        if self.valuation_service is None:
            from app.services.quant_research.valuation_sync_service import ValuationSyncService

            self.valuation_service = ValuationSyncService()
        result = await self.valuation_service.sync(trade_date, trade_date)
        return result.get("updated_quotes", 0)

    async def run_day(self, trade_date: str, progress_callback=None, advance_watermark: bool = True) -> dict:
        quotes = await self.sync_quotes_for_day(trade_date, progress_callback)
        valuations = await self.sync_valuations_for_day(trade_date)
        validation = await self.validate_trade_date(trade_date)
        if not validation["valid"]:
            raise RuntimeError(f"Research data validation failed for {trade_date}")
        if advance_watermark:
            state = await self.get_state()
            await self.save_state({
                **state,
                "initialized": True,
                "last_successful_trade_date": trade_date,
                "last_validation_at": validation["checked_at"],
                "failure_summary": None,
            })
        return {"quotes": quotes, "valuations": valuations, "validation": validation}

    async def validate_trade_date(self, trade_date: str) -> dict:
        """Validate persisted research quotes and record the result on every row."""
        if self.validate_day_callback is not None:
            result = self.validate_day_callback(trade_date)
            if inspect.isawaitable(result):
                result = await result
            valid = bool(result.get("valid", False)) if isinstance(result, dict) else bool(result)
            errors = list(result.get("errors", [])) if isinstance(result, dict) else ([] if valid else ["custom validation failed"])
            return {"valid": valid, "errors": errors, "checked_at": datetime.now(timezone.utc).isoformat()}

        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()
        quotes = database["stock_daily_quotes"]
        rows = await quotes.find(
            {"trade_date": trade_date, "period": "daily", "data_source": "tushare"},
            {"_id": 0},
        ).to_list(None)
        errors: list[str] = []
        symbols: set[str] = set()
        pe_pb_missing = 0
        for row in rows:
            symbol = str(row.get("symbol", ""))
            if not symbol or symbol in symbols:
                errors.append(f"duplicate or missing symbol: {symbol or '<empty>'}")
            symbols.add(symbol)
            raw_prices = [self._finite_positive(row.get(f"raw_{field}")) for field in ("open", "high", "low", "close")]
            qfq_prices = [self._finite_positive(row.get(f"qfq_{field}")) for field in ("open", "high", "low", "close")]
            factor = self._finite_positive(row.get("adj_factor"))
            if not all(raw_prices) or not all(qfq_prices) or factor is None:
                errors.append(f"{symbol}: missing or invalid price/factor")
                continue
            raw_open, raw_high, raw_low, raw_close = raw_prices
            if raw_high < max(raw_open, raw_close) or raw_low > min(raw_open, raw_close):
                errors.append(f"{symbol}: invalid OHLC bounds")
            if row.get("pe") is None or row.get("pb") is None:
                pe_pb_missing += 1
        if not rows:
            errors.append("no research daily quotes saved")
        checked_at = datetime.now(timezone.utc).isoformat()
        validation = {
            "status": "passed" if not errors else "failed",
            "checked_at": checked_at,
            "errors": errors,
            "pe_pb_missing": pe_pb_missing,
        }
        await quotes.update_many(
            {"trade_date": trade_date, "period": "daily", "data_source": "tushare"},
            {"$set": {"validation": validation}},
        )
        return {"valid": not errors, "errors": errors, "checked_at": checked_at, "pe_pb_missing": pe_pb_missing}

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

    @staticmethod
    def _finite_positive(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) and number > 0 else None
