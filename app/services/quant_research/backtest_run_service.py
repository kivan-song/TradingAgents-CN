"""将不可变因子快照和原始行情串成可查询的回测结果。"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import logging
import math
from typing import Any
from uuid import uuid4

from pymongo.errors import (
    AutoReconnect,
    ConnectionFailure,
    DuplicateKeyError,
    ServerSelectionTimeoutError,
)

from app.core.async_retry import async_retry
from app.core.config import settings
from app.core.database import get_redis_client
from app.core.redis_client import RedisService
from app.services.quant_research.backtest_service import BacktestService
from app.services.quant_research.benchmark_index_service import BenchmarkIndexService
from app.services.quant_research.experiment_service import ExperimentService
from app.services.quant_research.portfolio_construction import (
    PortfolioConstraints,
    build_target_weights,
)
from app.services.quant_research.strategy_registry import StrategyRegistry

logger = logging.getLogger(__name__)


class BacktestAlreadyRunningError(RuntimeError):
    """同一研究运行已有回测任务正在执行。"""


class BacktestTaskAlreadyActiveError(RuntimeError):
    """同一研究运行已有排队或执行中的回测任务。"""


class ResearchRunRebuildRequiredError(ValueError):
    """旧版研究运行缺少回测定义字段，必须重建。"""

    error_code = "research_run_rebuild_required"

    def __init__(self, missing_fields: list[str]):
        self.missing_fields = tuple(missing_fields)
        super().__init__(
            f"{self.error_code}:missing_{','.join(self.missing_fields)}:"
            "请重建研究运行后再创建回测"
        )


class UnsupportedResearchRunDefinitionError(ValueError):
    """当前回测引擎不支持该研究定义，必须重建后再执行。"""

    error_code = "research_run_rebuild_required"

    def __init__(self, unsupported_fields: list[tuple[str, Any]]):
        details = ":".join(f"{field}={value}" for field, value in unsupported_fields)
        super().__init__(
            f"{self.error_code}:{details}:请重建研究运行后再创建回测"
        )


class BacktestRunService:
    collection_name = "quant_research_backtests"
    market_data_batch_size = 10_000
    backtest_lock_prefix = "quant-research:backtest-lock"
    backtest_lock_timeout = 3600
    cost_rules = {"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005}

    def __init__(
        self,
        database: Any,
        redis_service: RedisService | None = None,
        *,
        mongo_retry_attempts: int | None = None,
        mongo_retry_backoff_seconds: float | None = None,
        stale_timeout_seconds: int | None = None,
        heartbeat_interval_seconds: float | None = None,
    ):
        self.database = database
        self.redis_service = redis_service
        self.backtests = database[self.collection_name]
        self.runs = database["quant_research_runs"]
        self.snapshots = database["quant_research_factor_snapshots"]
        self.quotes = database["stock_daily_quotes"]
        self.mongo_retry_attempts = (
            settings.MONGO_RETRY_ATTEMPTS
            if mongo_retry_attempts is None
            else mongo_retry_attempts
        )
        self.mongo_retry_backoff_seconds = (
            settings.MONGO_RETRY_BACKOFF_SECONDS
            if mongo_retry_backoff_seconds is None
            else mongo_retry_backoff_seconds
        )
        self.stale_timeout_seconds = (
            settings.BACKTEST_STALE_TIMEOUT_SECONDS
            if stale_timeout_seconds is None
            else stale_timeout_seconds
        )
        self.heartbeat_interval_seconds = (
            settings.BACKTEST_HEARTBEAT_INTERVAL_SECONDS
            if heartbeat_interval_seconds is None
            else heartbeat_interval_seconds
        )
        self._progress_state: dict[str, Any] = {}

    async def _retry_mongo(self, operation, operation_name: str):
        return await async_retry(
            operation=operation,
            retryable_exceptions=(
                ServerSelectionTimeoutError,
                AutoReconnect,
                ConnectionFailure,
            ),
            max_attempts=self.mongo_retry_attempts,
            initial_delay_seconds=self.mongo_retry_backoff_seconds,
            operation_name=operation_name,
        )

    def _set_progress_state(
        self,
        *,
        stage: str,
        progress_percent: int,
        message: str,
        current_date: date | None = None,
        completed: int | None = None,
        total: int | None = None,
    ) -> None:
        self._progress_state = {
            "stage": stage,
            "progress_percent": max(0, min(100, int(progress_percent))),
            "progress_message": message,
            "progress_current_date": current_date,
            "progress_completed": completed,
            "progress_total": total,
        }

    def _progress_fields(self) -> dict[str, Any]:
        fields = dict(self._progress_state)
        current_date = fields.get("progress_current_date")
        if isinstance(current_date, date):
            fields["progress_current_date"] = current_date.isoformat()
        return fields

    def _on_backtest_progress(
        self, current_date: date, completed: int, total: int
    ) -> None:
        percent = 30 if total <= 0 else 30 + round(65 * completed / total)
        self._set_progress_state(
            stage="computing_backtest",
            progress_percent=percent,
            message=f"正在计算交易日 {current_date.isoformat()}（{completed}/{total}）",
            current_date=current_date,
            completed=completed,
            total=total,
        )

    async def _update_backtest(self, backtest_id: str, fields: dict[str, Any]) -> None:
        await self._retry_mongo(
            lambda: self.backtests.update_one(
                {"backtest_id": backtest_id}, {"$set": fields}
            ),
            "更新回测状态",
        )

    async def _heartbeat(self, backtest_id: str) -> None:
        while True:
            try:
                await asyncio.sleep(self.heartbeat_interval_seconds)
                await self._retry_mongo(
                    lambda: self.backtests.update_one(
                        {
                            "backtest_id": backtest_id,
                            "status": "running",
                            "finished_at": None,
                        },
                        {
                            "$set": {
                                "heartbeat_at": datetime.now(timezone.utc),
                                **self._progress_fields(),
                            }
                        },
                    ),
                    "更新回测心跳",
                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.error(
                    "回测心跳更新失败: backtest_id=%s exception_type=%s",
                    backtest_id,
                    type(error).__name__,
                )

    async def recover_stale_backtests(self, now: datetime | None = None) -> None:
        recovered_at = now or datetime.now(timezone.utc)
        cutoff = recovered_at - timedelta(seconds=self.stale_timeout_seconds)
        await self._retry_mongo(
            lambda: self.backtests.update_many(
                {
                    "status": "running",
                    "finished_at": None,
                    "$or": [
                        {"heartbeat_at": {"$ne": None, "$lt": cutoff}},
                        {"heartbeat_at": None, "started_at": {"$lt": cutoff}},
                    ],
                },
                {
                    "$set": {
                        "status": "failed",
                        "stage": "failed",
                        "finished_at": recovered_at,
                        "error_summary": "stale_backtest_recovered",
                    }
                },
            ),
            "回收超时回测",
        )

    async def run_stale_recovery_loop(
        self,
        stop_event: asyncio.Event,
        *,
        interval_seconds: float | None = None,
    ) -> None:
        """持续回收失去心跳的回测，避免故障记录长期停留在运行中。"""
        interval = (
            settings.BACKTEST_RECOVERY_INTERVAL_SECONDS
            if interval_seconds is None
            else interval_seconds
        )
        if interval <= 0:
            raise ValueError("回测回收间隔必须大于0秒")

        while not stop_event.is_set():
            try:
                await self.recover_stale_backtests()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("后台回收超时回测失败，将在下一周期重试")

            if stop_event.is_set():
                break
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue

    async def create_task(self, research_run_id: str) -> dict:
        research_run = await self._retry_mongo(
            lambda: self.runs.find_one(
                {"run_id": research_run_id}, {"_id": 0}
            ),
            "查询研究运行",
        )
        if research_run is None:
            raise KeyError("research_run_not_found")
        definition = research_run.get("definition")
        if not isinstance(definition, dict):
            raise ResearchRunRebuildRequiredError(
                ["initial_cash", "corporate_action_mode"]
            )
        missing_fields = [
            field
            for field in ("initial_cash", "corporate_action_mode")
            if field not in definition
        ]
        if missing_fields:
            raise ResearchRunRebuildRequiredError(missing_fields)
        self._validate_supported_definition(definition)

        reproducible_fields = (
            "experiment_id",
            "definition_hash",
            "strategy_version",
            "data_version",
            "research_source",
            "start_date",
            "end_date",
            "frequency",
            "universe_mode",
            "execution_rules_version",
            "definition",
        )
        document = {
            "backtest_id": f"backtest-{uuid4().hex}",
            "research_run_id": research_run_id,
            "status": "queued",
            "stage": "queued",
            "progress_percent": 0,
            "created_at": datetime.now(timezone.utc),
            "started_at": None,
            "finished_at": None,
            "error_summary": None,
            **{
                field: research_run[field]
                for field in reproducible_fields
                if field in research_run
            },
        }
        try:
            await self._retry_mongo(
                lambda: self.backtests.insert_one(document),
                "创建回测任务",
            )
        except DuplicateKeyError as error:
            raise BacktestTaskAlreadyActiveError(research_run_id) from error
        document.pop("_id", None)
        return document

    async def list_for_research_run(self, research_run_id: str) -> list[dict]:
        async def load_documents():
            return await self.backtests.find(
                {"research_run_id": research_run_id}, {"_id": 0}
            ).sort("created_at", -1).to_list(None)

        documents = await self._retry_mongo(
            load_documents,
            "查询研究运行的回测任务",
        )
        return [dict(document) for document in documents]

    async def execute(self, backtest_id: str) -> None:
        task = await self.get(backtest_id)
        if task is None:
            raise KeyError("backtest_not_found")

        research_run_id = task["research_run_id"]
        lock_key = f"{self.backtest_lock_prefix}:{research_run_id}"
        redis_service = self.redis_service or RedisService(get_redis_client())
        lock_value = None
        heartbeat_task = None

        try:
            lock_value = await redis_service.acquire_lock(
                lock_key, timeout=self.backtest_lock_timeout
            )
            if not lock_value:
                raise BacktestAlreadyRunningError(research_run_id)
            self._progress_state = {}
            await self._update_backtest(
                backtest_id,
                {
                    "status": "running",
                    "stage": "loading_market_data",
                    "progress_percent": 5,
                    "started_at": datetime.now(timezone.utc),
                    "error_summary": None,
                },
            )
            heartbeat_task = asyncio.create_task(
                self._heartbeat(backtest_id),
                name=f"backtest-heartbeat:{backtest_id}",
            )
            self._set_progress_state(
                stage="loading_targets",
                progress_percent=10,
                message="正在加载研究定义与持仓目标",
            )
            await self._update_backtest(
                backtest_id,
                {
                    "status": "running",
                    **self._progress_fields(),
                },
            )
            result = await self._run_unlocked(research_run_id)
            result_fields = (
                "metrics",
                "equity_curve",
                "fills",
                "rejections",
                "cash",
                "positions",
                "market_data_version",
                "warning",
                "corporate_action_adjustments",
                "corporate_action_mode",
                "execution_rules_version",
                "target_portfolios",
                "portfolio_rules",
                "data_gaps",
                "effective_signal_dates",
                "signal_date_count",
                "effective_signal_count",
                "data_coverage",
                "warmup_days",
            )
            self._set_progress_state(
                stage="persisting_result",
                progress_percent=98,
                message="正在保存回测结果",
                current_date=self._progress_state.get("progress_current_date"),
                completed=self._progress_state.get("progress_completed"),
                total=self._progress_state.get("progress_total"),
            )
            await self._update_backtest(
                backtest_id,
                {
                    "status": "running",
                    **self._progress_fields(),
                },
            )
            self._set_progress_state(
                stage="completed",
                progress_percent=100,
                message="回测完成",
                current_date=self._progress_state.get("progress_current_date"),
                completed=self._progress_state.get("progress_completed"),
                total=self._progress_state.get("progress_total"),
            )
            await self._update_backtest(
                backtest_id,
                {
                    "status": "succeeded",
                    "finished_at": datetime.now(timezone.utc),
                    "error_summary": None,
                    **self._progress_fields(),
                    **{
                        field: result[field]
                        for field in result_fields
                        if field in result
                    },
                },
            )
        except Exception as error:
            logger.exception(
                "策略研究回测任务执行失败: backtest_id=%s exception_type=%s",
                backtest_id,
                type(error).__name__,
            )
            try:
                self._set_progress_state(
                    stage="failed",
                    progress_percent=self._progress_state.get("progress_percent", 0),
                    message="回测失败",
                    current_date=self._progress_state.get("progress_current_date"),
                    completed=self._progress_state.get("progress_completed"),
                    total=self._progress_state.get("progress_total"),
                )
                await self._update_backtest(
                    backtest_id,
                    {
                        "status": "failed",
                        "finished_at": datetime.now(timezone.utc),
                        "error_summary": f"{type(error).__name__}: {error}",
                        **self._progress_fields(),
                    },
                )
            except Exception as update_error:
                logger.error(
                    "回测失败状态回写失败: backtest_id=%s exception_type=%s",
                    backtest_id,
                    type(update_error).__name__,
                )
        finally:
            if heartbeat_task is not None:
                heartbeat_task.cancel()
                try:
                    await heartbeat_task
                except asyncio.CancelledError:
                    pass
            if lock_value:
                try:
                    await redis_service.release_lock(lock_key, lock_value)
                except Exception:
                    logger.exception("回测分布式锁释放失败: %s", lock_key)

    async def run(self, research_run_id: str) -> dict:
        lock_key = f"{self.backtest_lock_prefix}:{research_run_id}"
        redis_service = self.redis_service or RedisService(get_redis_client())
        lock_value = await redis_service.acquire_lock(
            lock_key, timeout=self.backtest_lock_timeout
        )
        if not lock_value:
            raise BacktestAlreadyRunningError(research_run_id)

        try:
            return await self._run_unlocked(research_run_id)
        finally:
            try:
                await redis_service.release_lock(lock_key, lock_value)
            except Exception:
                logger.exception("回测分布式锁释放失败: %s", lock_key)

    async def _run_unlocked(self, research_run_id: str) -> dict:
        self._set_progress_state(
            stage="loading_definition",
            progress_percent=5,
            message="正在加载研究定义",
        )
        research_run = await self._retry_mongo(
            lambda: self.runs.find_one({"run_id": research_run_id}, {"_id": 0}),
            "查询研究运行",
        )
        if research_run is None:
            raise KeyError("research_run_not_found")
        if not research_run.get("experiment_id"):
            raise ValueError("experiment_id_missing")
        plans = research_run.get("plans", [])
        if not plans:
            raise ValueError("rebalance_plan_missing")
        definition = research_run.get("definition")
        if not isinstance(definition, dict):
            raise ValueError("experiment_definition_missing")
        self._validate_supported_definition(definition)
        experiment = {
            "experiment_id": research_run["experiment_id"],
            "definition_hash": research_run.get("definition_hash"),
            "definition": definition,
        }
        if not experiment["definition_hash"]:
            raise ValueError("experiment_definition_missing")
        portfolio_rules = None
        target_portfolios = None
        self._set_progress_state(
            stage="loading_targets",
            progress_percent=10,
            message="正在加载信号快照与持仓目标",
        )
        if definition.get("strategy_id") == "a_share_defensive_multifactor_v3":
            (
                target_portfolios,
                portfolio_rules,
                data_gaps,
            ) = await self._load_defensive_targets(
                experiment["experiment_id"],
                plans,
                research_run.get("data_unavailable_signal_dates"),
            )
            gap_dates = {
                self._as_date(item["signal_date"])
                for item in data_gaps
            }
            rebalance_targets = {
                signal_date: weights
                for signal_date, weights in target_portfolios.items()
                if signal_date not in gap_dates
            }
        else:
            rebalance_targets = await self._load_targets(
                experiment["experiment_id"], plans, definition["top_n"]
            )
        execution_rules_version = definition.get(
            "execution_rules_version", "raw_open_close_v1"
        )
        corporate_action_mode = definition["corporate_action_mode"]
        self._set_progress_state(
            stage="loading_market_data",
            progress_percent=20,
            message="正在加载历史行情",
        )
        trading_days, prices_by_date, data_version = await self._load_market_data(
            definition["start_date"],
            self._as_date(definition["end_date"]) + timedelta(days=31),
            require_qfq_close=(corporate_action_mode == "qfq_total_return_chain_v1"),
        )
        if data_version["status"] != "verified":
            reason = data_version.get("reason", "unknown")
            raise ValueError(f"data_version_unverified:{reason}")
        risk_config = definition.get("risk_config")
        risk_enabled = self._risk_enabled(risk_config)
        if risk_enabled and corporate_action_mode != "qfq_total_return_chain_v1":
            raise ValueError("risk_requires_total_return_definition")
        benchmark_by_date = None
        benchmark_version = None
        if risk_enabled:
            self._set_progress_state(
                stage="loading_benchmark",
                progress_percent=25,
                message="正在加载风险控制基准",
            )
            benchmark_records = await self._retry_mongo(
                lambda: self._load_verified_benchmark(trading_days),
                "加载风险控制基准",
            )
            benchmark_by_date = {
                self._as_date(record["trade_date"]): {"close": record["close"]}
                for record in benchmark_records
            }
            benchmark_version = self._benchmark_version(benchmark_records)
        run_arguments = (
            trading_days,
            rebalance_targets,
            prices_by_date,
            definition["initial_cash"],
            self.cost_rules,
            corporate_action_mode,
        )
        backtest_service = BacktestService()
        backtest_service.progress_callback = self._on_backtest_progress
        self._set_progress_state(
            stage="computing_backtest",
            progress_percent=30,
            message="正在计算交易日",
        )
        if risk_enabled:
            result = await asyncio.to_thread(
                backtest_service.run,
                *run_arguments,
                benchmark_by_date=benchmark_by_date,
                risk_config=risk_config,
            )
        else:
            result = await asyncio.to_thread(backtest_service.run, *run_arguments)
        result = self._serialize_dates(result)
        result_definition = dict(definition)
        if benchmark_version is not None:
            result_definition["benchmark_version"] = benchmark_version
        document = {
            "backtest_id": f"{experiment['experiment_id']}:{execution_rules_version}",
            "experiment_id": experiment["experiment_id"],
            "definition_hash": experiment["definition_hash"],
            "definition": result_definition,
            "research_run_id": research_run_id,
            "strategy_version": definition["strategy_id"],
            "data_version": definition["data_version"],
            "market_data_version": data_version,
            "corporate_action_mode": corporate_action_mode,
            "warning": (
                "公司行动按前复权总收益链计量，不提供逐笔分红流水。"
                if corporate_action_mode == "qfq_total_return_chain_v1"
                else "不含公司行动调整"
            ),
            "execution_rules_version": execution_rules_version,
            **result,
        }
        if benchmark_version is not None:
            document["benchmark_version"] = benchmark_version
        if portfolio_rules is not None:
            signal_dates = self._ordered_signal_dates(plans)
            gap_dates = {
                self._as_date(item["signal_date"])
                for item in data_gaps
            }
            effective_signal_dates = [
                signal_date for signal_date in signal_dates if signal_date not in gap_dates
            ]
            document["target_portfolios"] = {
                signal_date.isoformat(): dict(weights)
                for signal_date, weights in target_portfolios.items()
            }
            document["portfolio_rules"] = portfolio_rules
            document["data_gaps"] = data_gaps
            document["effective_signal_dates"] = [
                signal_date.isoformat() for signal_date in effective_signal_dates
            ]
            document["signal_date_count"] = len(signal_dates)
            document["effective_signal_count"] = len(effective_signal_dates)
            document["data_coverage"] = (
                len(effective_signal_dates) / len(signal_dates)
                if signal_dates
                else 0.0
            )
            document["warmup_days"] = (
                (effective_signal_dates[0] - signal_dates[0]).days
                if effective_signal_dates
                else 0
            )
        return document

    async def _load_verified_benchmark(self, trading_days: list[date]) -> list[dict]:
        if not trading_days:
            raise ValueError("benchmark_data_incomplete:000300.SH")
        return await BenchmarkIndexService(self.database).load_verified(
            trading_days[0], trading_days[-1]
        )

    @staticmethod
    def _risk_enabled(risk_config: Any) -> bool:
        return isinstance(risk_config, dict) and risk_config.get("enabled") is True

    @staticmethod
    def _benchmark_version(records: list[dict]) -> dict[str, Any]:
        normalized = [
            {
                "index_code": str(record.get("index_code") or "000300.SH"),
                "trade_date": BacktestRunService._as_date(record["trade_date"]).isoformat(),
                "close": float(record["close"]),
            }
            for record in records
        ]
        normalized.sort(key=lambda record: record["trade_date"])
        encoded = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return {
            "index_code": "000300.SH",
            "first_trade_date": normalized[0]["trade_date"],
            "last_trade_date": normalized[-1]["trade_date"],
            "record_count": len(normalized),
            "content_hash": hashlib.sha256(encoded).hexdigest(),
        }

    async def get(self, backtest_id: str) -> dict | None:
        document = await self._retry_mongo(
            lambda: self.backtests.find_one(
                {"backtest_id": backtest_id}, {"_id": 0}
            ),
            "查询回测任务",
        )
        return dict(document) if document else None

    async def compare(self, backtest_ids: list[str]) -> list[dict]:
        if len(backtest_ids) < 2:
            raise ValueError("at_least_two_backtests_required")

        async def load_documents():
            return await self.backtests.find(
                {"backtest_id": {"$in": backtest_ids}}, {"_id": 0}
            ).to_list(None)

        documents = await self._retry_mongo(
            load_documents,
            "查询待比较回测",
        )
        if len(documents) != len(set(backtest_ids)):
            raise KeyError("backtest_not_found")
        experiment_service = ExperimentService()
        for document in documents[1:]:
            experiment_service.assert_comparable(documents[0], document)
        if any(
            item.get("market_data_version") != documents[0].get("market_data_version")
            for item in documents[1:]
        ):
            raise ValueError("experiments_not_comparable:market_data_version")
        return sorted(documents, key=lambda item: item["backtest_id"])

    async def _load_targets(
        self, experiment_id: str, plans: list[dict], top_n: int
    ) -> dict[date, list[str]]:
        targets: dict[date, list[str]] = {}
        for plan in plans:
            signal_date = self._as_date(plan["signal_date"])
            async def load_rows():
                return await self.snapshots.find(
                    {
                        "experiment_id": experiment_id,
                        "signal_trade_date": signal_date.isoformat(),
                    },
                    {"_id": 0, "symbol": 1, "rank": 1},
                ).sort("rank", 1).to_list(top_n)

            rows = await self._retry_mongo(
                load_rows,
                f"加载信号日快照:{signal_date.isoformat()}",
            )
            targets[signal_date] = [str(row["symbol"]).split(".")[0].zfill(6) for row in rows]
        return targets

    async def _load_defensive_targets(
        self,
        experiment_id: str,
        plans: list[dict],
        data_unavailable_signal_dates: list[dict] | None = None,
    ) -> tuple[
        dict[date, dict[str, float]],
        dict[str, float | int | str],
        list[dict[str, Any]],
    ]:
        constraints, rule_summary = self._defensive_portfolio_rules()
        targets: dict[date, dict[str, float]] = {}
        data_gaps: list[dict[str, Any]] = []
        unavailable_by_date = {
            str(item.get("signal_date")): item
            for item in data_unavailable_signal_dates or []
            if isinstance(item, dict) and item.get("signal_date")
        }
        current_codes: set[str] = set()
        previous_target: dict[str, float] | None = None
        for signal_date in self._ordered_signal_dates(plans):
            async def load_rows():
                return await self.snapshots.find(
                    {
                        "experiment_id": experiment_id,
                        "signal_trade_date": signal_date.isoformat(),
                    },
                    {
                        "_id": 0,
                        "symbol": 1,
                        "code": 1,
                        "rank": 1,
                        "industry": 1,
                        "factor_scores": 1,
                    },
                ).sort("rank", 1).to_list(None)

            rows = await self._retry_mongo(
                load_rows,
                f"加载防御快照:{signal_date.isoformat()}",
            )
            if not rows:
                diagnostic = unavailable_by_date.get(signal_date.isoformat(), {})
                data_gaps.append(
                    {
                        "signal_date": signal_date.isoformat(),
                        "reason": diagnostic.get("reason", "snapshot_missing"),
                        "snapshot_exclusions": dict(
                            diagnostic.get("snapshot_exclusions", {})
                        ),
                        "universe_exclusions": dict(
                            diagnostic.get("universe_exclusions", {})
                        ),
                    }
                )
                targets[signal_date] = dict(previous_target or {})
                continue
            ranked = [
                self._defensive_snapshot_security(row, signal_date)
                for row in rows
            ]
            targets[signal_date] = build_target_weights(
                ranked, current_codes, constraints
            )
            previous_target = dict(targets[signal_date])
            current_codes = set(targets[signal_date])
        return targets, rule_summary, data_gaps

    @classmethod
    def _ordered_signal_dates(cls, plans: list[dict]) -> list[date]:
        signal_dates = sorted(cls._as_date(plan["signal_date"]) for plan in plans)
        for previous_date, signal_date in zip(signal_dates, signal_dates[1:]):
            if signal_date == previous_date:
                raise ValueError(f"duplicate_signal_date:{signal_date.isoformat()}")
        return signal_dates

    @staticmethod
    def _defensive_portfolio_rules() -> tuple[PortfolioConstraints, dict[str, float | int | str]]:
        strategy = StrategyRegistry().get("a_share_defensive_multifactor_v3")
        raw_constraints = dict(strategy["portfolio_constraints"])
        weighting = str(raw_constraints.pop("weighting"))
        constraints = PortfolioConstraints(
            max_positions=int(strategy["top_n"]), **raw_constraints
        )
        return constraints, {
            "max_positions": constraints.max_positions,
            "entry_rank": constraints.entry_rank,
            "hold_rank": constraints.hold_rank,
            "max_replacements": constraints.max_replacements,
            "max_stock_weight": constraints.max_stock_weight,
            "max_industry_weight": constraints.max_industry_weight,
            "weighting": weighting,
        }

    @staticmethod
    def _defensive_snapshot_security(row: dict, signal_date: date) -> dict:
        code = str(row.get("symbol") or row.get("code") or "").split(".")[0].zfill(6)
        if not code or code == "000000":
            raise ValueError(
                f"invalid_defensive_snapshot:{signal_date.isoformat()}:unknown:code"
            )
        try:
            rank = float(row.get("rank"))
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(
                f"invalid_defensive_snapshot:{signal_date.isoformat()}:{code}:rank"
            ) from error
        if not math.isfinite(rank) or rank <= 0:
            raise ValueError(
                f"invalid_defensive_snapshot:{signal_date.isoformat()}:{code}:rank"
            )
        industry = str(row.get("industry") or "").strip()
        if not industry:
            raise ValueError(
                f"invalid_defensive_snapshot:{signal_date.isoformat()}:{code}:industry"
            )
        factor_scores = row.get("factor_scores")
        if not isinstance(factor_scores, dict):
            raise ValueError(
                f"invalid_defensive_snapshot:{signal_date.isoformat()}:{code}:factor_scores"
            )
        try:
            volatility = float(factor_scores.get("volatility_60d"))
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(
                f"invalid_defensive_snapshot:{signal_date.isoformat()}:{code}:volatility_60d"
            ) from error
        if not math.isfinite(volatility) or volatility <= 0:
            raise ValueError(
                f"invalid_defensive_snapshot:{signal_date.isoformat()}:{code}:volatility_60d"
            )
        return {
            "code": code,
            "rank": rank,
            "industry": industry,
            "volatility_60d": volatility,
        }

    async def _load_market_data(
        self, start_date: Any, end_date: Any, require_qfq_close: bool = False
    ) -> tuple[list[date], dict[date, dict[str, dict]], dict]:
        return await self._retry_mongo(
            lambda: self._load_market_data_once(
                start_date, end_date, require_qfq_close=require_qfq_close
            ),
            "加载行情数据",
        )

    async def _load_market_data_once(
        self, start_date: Any, end_date: Any, require_qfq_close: bool = False
    ) -> tuple[list[date], dict[date, dict[str, dict]], dict]:
        cursor = self.quotes.find(
            {"period": "daily", "data_source": "tushare", "trade_date": {"$gte": str(start_date), "$lte": str(end_date)}},
            {"_id": 1, "trade_date": 1, "code": 1, "symbol": 1, "raw_open": 1, "raw_close": 1, "qfq_close": 1, "updated_at": 1},
        ).batch_size(self.market_data_batch_size)
        prices: dict[date, dict[str, dict]] = {}
        latest_updated = ""
        has_rows = False
        has_missing_updated_at = False
        has_missing_qfq_close = False
        async for row in cursor:
            has_rows = True
            updated_at = row.get("updated_at")
            if not updated_at:
                object_id = row.get("_id")
                updated_at = getattr(object_id, "generation_time", None)
            if not updated_at:
                has_missing_updated_at = True
            trade_date = self._as_date(row["trade_date"])
            code = str(row.get("code") or row.get("symbol")).split(".")[0].zfill(6)
            prices.setdefault(trade_date, {})[code] = row
            if require_qfq_close:
                try:
                    qfq_close = float(row.get("qfq_close"))
                    has_missing_qfq_close |= (
                        not math.isfinite(qfq_close) or qfq_close <= 0
                    )
                except (TypeError, ValueError, OverflowError):
                    has_missing_qfq_close = True
            if updated_at:
                latest_updated = max(latest_updated, str(updated_at))
        version = {
            "status": "unverified",
            "source": "tushare",
            "covered_start": str(start_date),
            "covered_end": str(end_date),
        }
        if not has_rows:
            return [], {}, {**version, "reason": "no_market_data"}
        if has_missing_updated_at:
            return [], {}, {**version, "reason": "missing_updated_at"}
        if has_missing_qfq_close:
            return [], {}, {**version, "reason": "missing_qfq_close"}
        return sorted(prices), prices, {
            **version,
            "status": "verified",
            "maximum_updated_at": latest_updated,
        }

    @staticmethod
    def _as_date(value: Any) -> date:
        return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])

    @staticmethod
    def _validate_supported_definition(definition: dict) -> None:
        execution_rules_version = definition.get(
            "execution_rules_version", "raw_open_close_v1"
        )
        corporate_action_mode = definition.get("corporate_action_mode")
        supported_pairs = {
            ("raw_open_close_v1", "unadjusted_raw_price"),
            ("total_return_v2", "qfq_total_return_chain_v1"),
        }
        if (execution_rules_version, corporate_action_mode) in supported_pairs:
            return
        unsupported_fields = [
            ("unsupported_execution_rules_version", execution_rules_version),
            ("unsupported_corporate_action_mode", corporate_action_mode),
        ]
        if unsupported_fields:
            raise UnsupportedResearchRunDefinitionError(unsupported_fields)

    @staticmethod
    def _serialize_dates(value: Any) -> Any:
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, dict):
            return {key: BacktestRunService._serialize_dates(item) for key, item in value.items()}
        if isinstance(value, list):
            return [BacktestRunService._serialize_dates(item) for item in value]
        if isinstance(value, tuple):
            return [BacktestRunService._serialize_dates(item) for item in value]
        return value
