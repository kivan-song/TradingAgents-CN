import asyncio
from datetime import date, timedelta
from math import sqrt
from statistics import mean
from typing import Any, Iterable, Mapping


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
        basics = database["stock_basic_info"]
        async def load_sync_state() -> dict[str, Any] | None:
            try:
                return await database["research_market_data_sync_state"].find_one(
                    {"_id": "research_market_data"}, {"_id": 0}
                )
            except KeyError:
                return None

        (
            sync_state,
            latest_quote,
            latest_financial,
            daily_quotes_count,
            financial_records_count,
            stock_basic_count,
        ) = await asyncio.gather(
            load_sync_state(),
            quotes.find({}, {"trade_date": 1, "_id": 0})
            .sort("trade_date", -1)
            .limit(1)
            .to_list(1),
            financials.find({}, {"ann_date": 1, "_id": 0})
            .sort("ann_date", -1)
            .limit(1)
            .to_list(1),
            quotes.count_documents({}),
            financials.count_documents({}),
            basics.count_documents({}),
        )
        sync_state = sync_state or {}
        requirements = [
            {
                "id": "stock_basics",
                "ready": bool(stock_basic_count),
                "count": stock_basic_count,
            },
            {
                "id": "daily_quotes",
                "ready": bool(daily_quotes_count),
                "count": daily_quotes_count,
            },
            {
                "id": "financial_records",
                "ready": bool(financial_records_count),
                "count": financial_records_count,
            },
        ]
        blocking_reasons = [
            f"missing_{requirement['id']}"
            for requirement in requirements
            if not requirement["ready"]
        ]

        return {
            "stock_basic_count": stock_basic_count,
            "daily_quotes_count": daily_quotes_count,
            "financial_records_count": financial_records_count,
            "latest_daily_quote_date": latest_quote[0].get("trade_date") if latest_quote else None,
            "latest_financial_announcement_date": (
                latest_financial[0].get("ann_date") if latest_financial else None
            ),
            "last_successful_trade_date": sync_state.get("last_successful_trade_date"),
            "last_validation_at": sync_state.get("last_validation_at"),
            "validation_status": (
                "failed" if sync_state.get("failure_summary")
                else "passed" if sync_state.get("last_validation_at")
                else "pending"
            ),
            "scheduler_job_id": "research_market_data_sync",
            "ready": not blocking_reasons,
            "blocking_reasons": blocking_reasons,
            "requirements": requirements,
        }

    async def load_snapshot(
        self, signal_date: date, research_source: str = "tushare"
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Load a point-in-time snapshot from the application's market-data store."""
        database = self.database
        if database is None:
            from app.core.database import get_mongo_db

            database = get_mongo_db()

        basics = await database["stock_basic_info"].find(
            {},
            {
                "code": 1,
                "symbol": 1,
                "name": 1,
                "list_date": 1,
                "industry": 1,
                "industry_as_of_date": 1,
                "industry_updated_at": 1,
                "updated_at": 1,
                "_id": 0,
            },
        ).to_list(None)
        lookback_start = (signal_date - timedelta(days=180)).isoformat()
        quote_history = await database["stock_daily_quotes"].find(
            {
                "period": "daily",
                "data_source": research_source,
                "trade_date": {
                    "$gte": lookback_start,
                    "$lte": signal_date.isoformat(),
                },
            },
            {
                "_id": 0,
                "code": 1,
                "symbol": 1,
                "trade_date": 1,
                "updated_at": 1,
                "close": 1,
                "qfq_close": 1,
                "pe": 1,
                "pb": 1,
                "suspended": 1,
            },
        ).to_list(None)
        financial_records = await database["stock_financial_data"].find(
            {
                "$or": [
                    {
                        "ann_date": {
                            "$regex": r"^\d{4}-\d{2}-\d{2}$",
                            "$lte": signal_date.isoformat(),
                        }
                    },
                    {
                        "ann_date": {
                            "$regex": r"^\d{8}$",
                            "$lte": signal_date.strftime("%Y%m%d"),
                        }
                    },
                ]
            },
            {
                "_id": 0,
                "code": 1,
                "symbol": 1,
                "ann_date": 1,
                "roe": 1,
                "n_cashflow_act": 1,
                "operating_cashflow": 1,
                "net_income": 1,
            },
        ).to_list(None)

        return self.assemble_snapshot(
            basics, quote_history, financial_records, signal_date
        )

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

    def assemble_snapshot(
        self,
        basics: Iterable[dict[str, Any]],
        quote_history: Iterable[dict[str, Any]],
        financial_records: Iterable[dict[str, Any]],
        signal_date: date,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Create point-in-time factor inputs from normalized source records."""
        basics_by_code = {
            self._normalize_code(basic.get("code") or basic.get("symbol")): basic
            for basic in basics
            if basic.get("code") or basic.get("symbol")
        }
        quotes_by_code: dict[str, dict[str, dict[str, Any]]] = {}
        for quote in quote_history:
            code = self._normalize_code(quote.get("code") or quote.get("symbol"))
            trade_date = str(quote.get("trade_date", ""))
            if code and trade_date and trade_date <= signal_date.isoformat():
                daily_quotes = quotes_by_code.setdefault(code, {})
                existing_quote = daily_quotes.get(trade_date)
                if existing_quote is None or str(quote.get("updated_at", "")) >= str(
                    existing_quote.get("updated_at", "")
                ):
                    daily_quotes[trade_date] = quote

        financials_by_code: dict[str, list[dict[str, Any]]] = {}
        for record in financial_records:
            code = self._normalize_code(record.get("code") or record.get("symbol"))
            if code:
                financials_by_code.setdefault(code, []).append(record)

        included: list[dict[str, Any]] = []
        exclusions: dict[str, int] = {}
        for code, basic in basics_by_code.items():
            history = [quotes_by_code.get(code, {})[day] for day in sorted(quotes_by_code.get(code, {}))]
            financial = self.select_financial_record(
                financials_by_code.get(code, []), signal_date
            )
            if len(history) < 61 or financial is None or not basic.get("list_date"):
                self._add_exclusion(exclusions, "missing_required_data")
                continue

            latest_quote = history[-1]
            close = self._as_positive_float(latest_quote.get("close"))
            pe = self._as_positive_float(latest_quote.get("pe"))
            pb = self._as_positive_float(latest_quote.get("pb"))
            roe = self._as_float(financial.get("roe"))
            net_income = self._as_positive_float(financial.get("net_income"))
            operating_cashflow = self._as_float(
                financial.get("n_cashflow_act", financial.get("operating_cashflow"))
            )
            qfq_close = self._as_positive_float(
                latest_quote.get("qfq_close", latest_quote.get("close"))
            )
            qfq_close_20_days_ago = self._as_positive_float(
                history[-21].get("qfq_close", history[-21].get("close"))
            )
            qfq_close_60_days_ago = self._as_positive_float(
                history[-61].get("qfq_close", history[-61].get("close"))
            )
            if None in (
                close, pe, pb, roe, net_income, operating_cashflow,
                qfq_close, qfq_close_20_days_ago, qfq_close_60_days_ago,
            ):
                self._add_exclusion(exclusions, "missing_required_data")
                continue

            qfq_closes = [
                self._as_positive_float(item.get("qfq_close", item.get("close")))
                for item in history[-61:]
            ]
            if any(value is None for value in qfq_closes):
                self._add_exclusion(exclusions, "missing_required_data")
                continue
            daily_returns = [
                qfq_closes[index] / qfq_closes[index - 1] - 1
                for index in range(1, len(qfq_closes))
            ]
            volatility_60d = sqrt(
                sum((item - mean(daily_returns)) ** 2 for item in daily_returns)
                / len(daily_returns)
            )

            included.append(
                {
                    "code": code,
                    "name": basic.get("name", ""),
                    "list_date": str(basic.get("list_date", "")),
                    "industry": self._industry_as_of(basic, signal_date),
                    "suspended": bool(latest_quote.get("suspended", False)),
                    "close": close,
                    "pe": pe,
                    "pb": pb,
                    "roe": roe,
                    "operating_cashflow_to_net_income": operating_cashflow / net_income,
                    "return_20d": (qfq_close / qfq_close_20_days_ago - 1) * 100,
                    "return_60d": (qfq_close / qfq_close_60_days_ago - 1) * 100,
                    "robust_trend_return": (qfq_closes[-11] / qfq_closes[0] - 1) * 100,
                    "return_10d": (qfq_closes[-1] / qfq_closes[-11] - 1) * 100,
                    "ma20_deviation": (qfq_closes[-1] / mean(qfq_closes[-20:]) - 1) * 100,
                    "volatility_60d": volatility_60d,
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
            if DataSnapshotService._parse_date(record.get("ann_date")) <= signal_date
        ]
        if not eligible_records:
            return None
        return max(
            eligible_records,
            key=lambda record: DataSnapshotService._parse_date(record["ann_date"]),
        )

    @staticmethod
    def _normalize_code(value: Any) -> str:
        return str(value or "").split(".")[0].zfill(6)

    @staticmethod
    def _parse_date(value: Any) -> date:
        date_text = str(value)
        if len(date_text) == 8 and date_text.isdigit():
            return date(int(date_text[:4]), int(date_text[4:6]), int(date_text[6:]))
        return date.fromisoformat(date_text[:10])

    @classmethod
    def _industry_as_of(cls, basic: Mapping[str, Any], signal_date: date) -> str:
        """只使用信号日已可知的行业信息，缺失或未来信息统一记为未知。"""

        industry = str(basic.get("industry") or "").strip()
        if not industry:
            return "未知"
        as_of = next(
            (
                basic.get(field)
                for field in (
                    "industry_as_of_date",
                    "industry_updated_at",
                    "updated_at",
                )
                if basic.get(field) is not None
            ),
            None,
        )
        if as_of is None:
            return industry
        try:
            return industry if cls._parse_date(as_of) <= signal_date else "未知"
        except (TypeError, ValueError):
            return "未知"

    @staticmethod
    def _as_float(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _as_positive_float(cls, value: Any) -> float | None:
        number = cls._as_float(value)
        return number if number is not None and number > 0 else None

    @staticmethod
    def _add_exclusion(exclusions: dict[str, int], reason: str) -> None:
        exclusions[reason] = exclusions.get(reason, 0) + 1
