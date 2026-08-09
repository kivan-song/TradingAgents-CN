from types import SimpleNamespace
from datetime import timedelta

import pytest

from app.services.scheduler_service import SchedulerService
import app.services.scheduler_service as scheduler_module


class FakeCollection:
    def __init__(self):
        self.records = []

    async def insert_one(self, record):
        record = dict(record)
        record["_id"] = "execution-1"
        self.records.append(record)
        return SimpleNamespace(inserted_id="execution-1")

    async def update_one(self, query, update):
        for record in self.records:
            if record["_id"] == query["_id"] and ("status" not in query or record["status"] == query["status"]):
                record.update(update["$set"])
                return SimpleNamespace(modified_count=1)
        return SimpleNamespace(modified_count=0)


class FakeScheduler:
    def add_listener(self, *_args):
        pass

    def add_job(self, *_args, **_kwargs):
        pass

    def get_job(self, job_id):
        return SimpleNamespace(name="研究日线与估值同步")


@pytest.mark.asyncio
async def test_execution_progress_updates_the_same_running_record():
    collection = FakeCollection()
    service = SchedulerService(FakeScheduler())
    service._get_db = lambda: SimpleNamespace(scheduler_executions=collection)

    execution_id = await service.create_execution("research_market_data_sync", is_manual=False)
    await service.update_execution(
        execution_id,
        stage="估值",
        progress=60,
        current_item="2026-08-03",
        processed_items=3,
        total_items=5,
        message="正在回填 PE/PB",
    )

    assert len(collection.records) == 1
    assert collection.records[0]["status"] == "running"
    assert collection.records[0]["stage"] == "估值"
    assert collection.records[0]["progress"] == 60
    assert collection.records[0]["processed_items"] == 3
    assert collection.records[0]["total_items"] == 5


@pytest.mark.asyncio
async def test_finish_execution_marks_the_existing_record_as_success():
    collection = FakeCollection()
    service = SchedulerService(FakeScheduler())
    service._get_db = lambda: SimpleNamespace(scheduler_executions=collection)

    execution_id = await service.create_execution("research_market_data_sync")
    await service.finish_execution(execution_id, status="success", summary={"saved": 12})

    assert len(collection.records) == 1
    assert collection.records[0]["status"] == "success"
    assert collection.records[0]["progress"] == 100
    assert collection.records[0]["summary"] == {"saved": 12}


@pytest.mark.asyncio
async def test_zombie_detection_uses_progress_heartbeat_and_records_duration(monkeypatch):
    now = scheduler_module.get_utc8_now()

    class Cursor:
        def __init__(self, records): self.records = records
        async def to_list(self, length): return self.records[:length]

    class Collection(FakeCollection):
        def find(self, query):
            threshold = query["$or"][0]["updated_at"]["$lt"]
            return Cursor([record for record in self.records if record["status"] == "running" and record["updated_at"] < threshold])

    collection = Collection()
    collection.records = [
        {"_id": "alive", "job_id": "research_market_data_sync", "status": "running", "timestamp": now - timedelta(hours=2), "updated_at": now - timedelta(minutes=1)},
        {"_id": "stale", "job_id": "research_market_data_sync", "status": "running", "timestamp": now - timedelta(hours=2), "updated_at": now - timedelta(minutes=31)},
    ]
    service = SchedulerService(FakeScheduler())
    service._get_db = lambda: SimpleNamespace(scheduler_executions=collection)

    await service._check_zombie_tasks()

    assert collection.records[0]["status"] == "running"
    assert collection.records[1]["status"] == "failed"
    assert collection.records[1]["execution_time"] >= 7200
    assert collection.records[1]["completed_at"]


@pytest.mark.asyncio
async def test_long_running_completion_closes_original_execution_record():
    now = scheduler_module.get_utc8_now()

    class Collection(FakeCollection):
        async def find_one(self, query, sort=None):
            matches = [record for record in self.records if record["job_id"] == query["job_id"] and record["status"] == query["status"]]
            return matches[-1] if matches else None

    collection = Collection()
    collection.records = [{"_id": "long-run", "job_id": "research_market_data_sync", "status": "running", "timestamp": now - timedelta(hours=2), "is_manual": True}]
    service = SchedulerService(FakeScheduler())
    service._get_db = lambda: SimpleNamespace(scheduler_executions=collection)

    await service._record_job_execution("research_market_data_sync", "success", execution_time=7200, progress=100)

    assert len(collection.records) == 1
    assert collection.records[0]["status"] == "success"
    assert collection.records[0]["execution_time"] == 7200
    assert collection.records[0]["completed_at"]
