import asyncio

from bson import ObjectId

from app.services.quant_research.sync_task_service import ResearchSyncTaskService


class FakeTasks:
    def __init__(self):
        self.records = {}

    async def insert_one(self, record):
        self.records[record["id"]] = record.copy()

    async def find_one_and_update(self, query, update, return_document):
        record = self.records.get(query["id"])
        if not record:
            return None
        record.update(update["$set"])
        return record.copy()

    async def find_one(self, query):
        record = self.records.get(query["id"])
        if not record or record["user_id"] != query.get("user_id", record["user_id"]):
            return None
        return record.copy()


class FakeRedis:
    def __init__(self):
        self.messages = []

    async def publish(self, channel, message):
        self.messages.append((channel, message))


def test_update_progress_persists_percentage_and_publishes_event():
    redis = FakeRedis()
    service = ResearchSyncTaskService(collection=FakeTasks(), redis=redis)
    task = asyncio.run(
        service.create_task("historical_quotes", "user-1", "2024-01-01", "2024-06-28")
    )

    updated = asyncio.run(service.update_progress(task["id"], 4, 10, "已同步 4/10 只股票"))

    assert updated["status"] == "running"
    assert updated["progress"] == 40
    assert updated["processed_count"] == 4
    assert redis.messages[-1][0] == f"quant_research_sync:{task['id']}"


def test_fail_task_keeps_error_and_terminal_status():
    service = ResearchSyncTaskService(collection=FakeTasks(), redis=FakeRedis())
    task = asyncio.run(
        service.create_task("historical_valuations", "user-1", "2024-01-01", "2024-06-28")
    )

    failed = asyncio.run(service.fail_task(task["id"], "Tushare token unavailable"))

    assert failed["status"] == "failed"
    assert failed["error"] == "Tushare token unavailable"


def test_get_task_removes_mongodb_internal_identifier():
    collection = FakeTasks()
    service = ResearchSyncTaskService(collection=collection, redis=FakeRedis())
    task = asyncio.run(
        service.create_task("historical_quotes", "user-1", "2024-01-01", "2024-06-28")
    )
    collection.records[task["id"]]["_id"] = ObjectId()

    found = asyncio.run(service.get_task(task["id"], "user-1"))

    assert "_id" not in found


def test_public_task_status_does_not_return_resume_symbol_list():
    collection = FakeTasks()
    service = ResearchSyncTaskService(collection=collection, redis=FakeRedis())
    task = asyncio.run(
        service.create_task(
            "historical_financials",
            "user-1",
            "2021-01-01",
            "2021-12-31",
            metadata={"symbols": ["000001", "000002"]},
        )
    )

    public_task = asyncio.run(service.get_task(task["id"], "user-1"))
    internal_task = asyncio.run(service.get_task_by_id(task["id"]))

    assert public_task["metadata"] == {"symbol_count": 2}
    assert internal_task["metadata"]["symbols"] == ["000001", "000002"]
