import json
from datetime import datetime
from uuid import uuid4

from pymongo import ReturnDocument

from app.utils.timezone import now_tz


class ResearchSyncTaskService:
    """Persist and publish strategy-research data preparation tasks."""

    def __init__(self, collection=None, redis=None):
        self.collection = collection
        self.redis = redis

    async def create_task(
        self,
        kind: str,
        user_id: str,
        start_date: str,
        end_date: str,
        metadata: dict | None = None,
    ) -> dict:
        collection = self._collection()
        now = now_tz()
        task = {
            "id": str(uuid4()),
            "kind": kind,
            "user_id": user_id,
            "start_date": start_date,
            "end_date": end_date,
            "status": "queued",
            "progress": 0,
            "processed_count": 0,
            "total_count": 0,
            "message": "等待启动",
            "error": None,
            "metadata": metadata or {},
            "created_at": now,
            "started_at": None,
            "completed_at": None,
            "updated_at": now,
        }
        await collection.insert_one(task)
        return self._public(task)

    async def start_task(self, task_id: str) -> dict | None:
        return await self._update(task_id, {"status": "running", "message": "正在准备数据"})

    async def update_progress(
        self,
        task_id: str,
        processed_count: int,
        total_count: int,
        message: str,
        metadata: dict | None = None,
    ) -> dict | None:
        progress = 0 if total_count == 0 else min(100, round(processed_count / total_count * 100))
        task = await self._update(
            task_id,
            {
                "status": "running",
                "processed_count": processed_count,
                "total_count": total_count,
                "progress": progress,
                "message": message,
                **({"metadata": metadata} if metadata is not None else {}),
            },
        )
        if task:
            await self._publish(task)
        return task

    async def complete_task(self, task_id: str, message: str) -> dict | None:
        task = await self._update(
            task_id,
            {"status": "completed", "progress": 100, "message": message, "error": None},
            terminal=True,
        )
        if task:
            await self._publish(task)
        return task

    async def fail_task(self, task_id: str, error: str) -> dict | None:
        task = await self._update(
            task_id,
            {"status": "failed", "message": "同步失败", "error": error},
            terminal=True,
        )
        if task:
            await self._publish(task)
        return task

    async def get_task(self, task_id: str, user_id: str) -> dict | None:
        return self._public(await self._collection().find_one({"id": task_id, "user_id": user_id}))

    async def get_task_by_id(self, task_id: str) -> dict | None:
        task = await self._collection().find_one({"id": task_id})
        if task is None:
            return None
        return {key: value for key, value in task.items() if key != "_id"}

    async def get_recent_tasks(self, user_id: str, limit: int = 10) -> list[dict]:
        cursor = self._collection().find({"user_id": user_id}).sort("created_at", -1).limit(limit)
        return [self._public(task) async for task in cursor]

    def _collection(self):
        if self.collection is None:
            from app.core.database import get_mongo_db

            self.collection = get_mongo_db()["quant_research_sync_tasks"]
        return self.collection

    async def _update(self, task_id: str, values: dict, terminal: bool = False) -> dict | None:
        now = now_tz()
        values = {**values, "updated_at": now}
        if values["status"] == "running":
            values["started_at"] = now
        if terminal:
            values["completed_at"] = now
        task = await self._collection().find_one_and_update(
            {"id": task_id}, {"$set": values}, return_document=ReturnDocument.AFTER
        )
        return self._public(task)

    async def _publish(self, task: dict) -> None:
        if self.redis is None:
            from app.core.database import get_redis_client

            self.redis = get_redis_client()
        await self.redis.publish(
            f"quant_research_sync:{task['id']}",
            json.dumps(task, ensure_ascii=False, default=self._json_default),
        )

    @staticmethod
    def _json_default(value):
        if isinstance(value, datetime):
            return value.isoformat()
        raise TypeError(f"Unsupported JSON value: {type(value)!r}")

    @staticmethod
    def _public(task: dict | None) -> dict | None:
        if task is None:
            return None
        result = {key: value for key, value in task.items() if key != "_id"}
        # 股票清单用于服务端续跑，不应随状态轮询反复返回数千项。
        metadata = result.get("metadata")
        if isinstance(metadata, dict) and "symbols" in metadata:
            metadata = dict(metadata)
            metadata["symbol_count"] = len(metadata.pop("symbols"))
            result["metadata"] = metadata
        return result
