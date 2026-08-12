"""研究运行与版本化因子快照的 MongoDB 仓储。"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any


class SnapshotRepository:
    """固定使用 tushare 研究源保存和读取因子快照。"""

    research_source = "tushare"
    _run_collection_name = "quant_research_runs"
    _snapshot_collection_name = "quant_research_factor_snapshots"

    def __init__(self, database: Any):
        self._runs = database[self._run_collection_name]
        self._snapshots = database[self._snapshot_collection_name]

    async def create_run(self, run: Mapping[str, Any] | Any) -> str:
        document = self._as_document(run)
        self._require_tushare(document)
        if "run_id" not in document:
            raise ValueError("run_id is required")
        now = datetime.now(timezone.utc)
        document["research_source"] = self.research_source
        document.setdefault("created_at", now)
        document["updated_at"] = now
        await self._runs.insert_one(document)
        return document["run_id"]

    async def update_run(self, run_id: str, updates: Mapping[str, Any]) -> bool:
        document = dict(updates)
        self._require_tushare(document)
        document["research_source"] = self.research_source
        document["updated_at"] = datetime.now(timezone.utc)
        result = await self._runs.update_one({"run_id": run_id}, {"$set": document})
        return result.matched_count == 1

    async def upsert_snapshots(self, snapshots: Sequence[Mapping[str, Any] | Any]) -> int:
        persisted = 0
        for snapshot in snapshots:
            document = self._as_document(snapshot)
            self._require_tushare(document)
            self._require_snapshot_fields(document)
            document["research_source"] = self.research_source
            query = {
                field: document[field]
                for field in (
                    "strategy_version",
                    "data_version",
                    "signal_trade_date",
                    "symbol",
                )
            }
            await self._snapshots.update_one(query, {"$set": document}, upsert=True)
            persisted += 1
        return persisted

    async def insert_experiment_snapshots(
        self, snapshots: Sequence[Mapping[str, Any] | Any]
    ) -> int:
        """实验快照仅允许首次写入，防止重跑篡改既有证据。"""
        persisted = 0
        for snapshot in snapshots:
            document = self._as_document(snapshot)
            self._require_tushare(document)
            self._require_snapshot_fields(document)
            experiment_id = document.get("experiment_id")
            if not experiment_id:
                raise ValueError("experiment_id is required")
            document["research_source"] = self.research_source
            key = {
                "experiment_id": experiment_id,
                "signal_trade_date": document["signal_trade_date"],
                "symbol": document["symbol"],
            }
            existing = await self._snapshots.find(key).to_list(1)
            if existing:
                raise ValueError("immutable_snapshot_exists")
            await self._snapshots.insert_one(document)
            persisted += 1
        return persisted

    async def list_snapshot_dates(
        self, strategy_version: str, data_version: str
    ) -> list[Any]:
        dates = await self._snapshots.distinct(
            "signal_trade_date",
            {
                "strategy_version": strategy_version,
                "data_version": data_version,
                "research_source": self.research_source,
            },
        )
        return sorted(dates)

    async def get_ranked_snapshot(
        self,
        strategy_version: str,
        data_version: str,
        signal_date: Any,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0
        ):
            raise ValueError("limit 必须为正整数")
        cursor = self._snapshots.find(
            {
                "strategy_version": strategy_version,
                "data_version": data_version,
                "signal_trade_date": signal_date,
                "research_source": self.research_source,
            }
        ).sort("rank", 1)
        if limit is not None:
            cursor = cursor.limit(limit)
        documents = await cursor.to_list(length=None)
        return [
            {key: value for key, value in document.items() if key != "_id"}
            for document in documents
        ]

    def _require_tushare(self, document: Mapping[str, Any]) -> None:
        source = document.get("research_source", self.research_source)
        if source != self.research_source:
            raise ValueError("research_source must be tushare")

    @staticmethod
    def _as_document(value: Mapping[str, Any] | Any) -> dict[str, Any]:
        if isinstance(value, Mapping):
            return dict(value)
        return value.model_dump(mode="python")

    @staticmethod
    def _require_snapshot_fields(document: Mapping[str, Any]) -> None:
        required = {
            "signal_trade_date",
            "planned_execution_date",
            "universe_mode",
            "strategy_version",
            "data_version",
            "rank",
            "symbol",
        }
        missing = sorted(field for field in required if field not in document)
        if missing:
            raise ValueError(f"snapshot fields are required: {', '.join(missing)}")
        if document.get("strategy_version") == "a_share_defensive_multifactor_v3":
            required_factor_scores = {
                "quality_score",
                "robust_trend_score",
                "low_volatility_score",
                "value_score",
                "volatility_60d",
                "composite_score",
            }
            factor_scores = document.get("factor_scores")
            missing_factor_scores = sorted(
                required_factor_scores - set(factor_scores or {})
            )
            if not document.get("industry") or missing_factor_scores:
                missing_fields = (["industry"] if not document.get("industry") else []) + [
                    f"factor_scores.{field}" for field in missing_factor_scores
                ]
                raise ValueError(
                    "defensive snapshot fields are required: "
                    + ", ".join(missing_fields)
                )
