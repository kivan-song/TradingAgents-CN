import asyncio
from contextlib import suppress

from app.services.quant_research.data_snapshot_service import DataSnapshotService


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, *_args):
        return self

    def limit(self, _limit):
        return self

    async def to_list(self, _length):
        return self.documents


class FakeCollection:
    def __init__(self, count, latest_document):
        self.count = count
        self.latest_document = latest_document

    async def count_documents(self, _query):
        return self.count

    def find(self, _query, _projection):
        return FakeCursor([self.latest_document] if self.latest_document else [])


class BlockingCursor(FakeCursor):
    def __init__(self, documents, probe, operation):
        super().__init__(documents)
        self.probe = probe
        self.operation = operation

    async def to_list(self, _length):
        self.probe.mark_started(self.operation)
        await self.probe.release.wait()
        return self.documents


class BlockingCollection(FakeCollection):
    def __init__(self, count, latest_document, probe, name):
        super().__init__(count, latest_document)
        self.probe = probe
        self.name = name

    async def count_documents(self, _query):
        self.probe.mark_started(f"{self.name}_count")
        await self.probe.release.wait()
        return self.count

    def find(self, _query, _projection):
        return BlockingCursor(
            [self.latest_document] if self.latest_document else [],
            self.probe,
            f"{self.name}_latest",
        )


class QueryProbe:
    def __init__(self):
        self.started = set()
        self.all_started = asyncio.Event()
        self.release = asyncio.Event()

    def mark_started(self, operation):
        self.started.add(operation)
        if len(self.started) == 5:
            self.all_started.set()


def test_data_status_reports_history_and_financial_readiness():
    database = {
        "stock_basic_info": FakeCollection(3_000, {"code": "600000"}),
        "stock_daily_quotes": FakeCollection(1_000, {"trade_date": "2024-06-28"}),
        "stock_financial_data": FakeCollection(500, {"ann_date": "2024-06-20"}),
    }

    status = asyncio.run(DataSnapshotService(database).get_data_status())

    assert status == {
        "stock_basic_count": 3_000,
        "daily_quotes_count": 1_000,
        "financial_records_count": 500,
        "latest_daily_quote_date": "2024-06-28",
        "latest_financial_announcement_date": "2024-06-20",
        "last_successful_trade_date": None,
        "last_validation_at": None,
        "validation_status": "pending",
        "scheduler_job_id": "research_market_data_sync",
        "ready": True,
        "blocking_reasons": [],
        "requirements": [
            {"id": "stock_basics", "ready": True, "count": 3_000},
            {"id": "daily_quotes", "ready": True, "count": 1_000},
            {"id": "financial_records", "ready": True, "count": 500},
        ],
    }


def test_data_status_explains_each_missing_research_requirement():
    database = {
        "stock_basic_info": FakeCollection(0, None),
        "stock_daily_quotes": FakeCollection(20, {"trade_date": "2024-06-28"}),
        "stock_financial_data": FakeCollection(0, None),
    }

    status = asyncio.run(DataSnapshotService(database).get_data_status())

    assert status["ready"] is False
    assert status["blocking_reasons"] == [
        "missing_stock_basics", "missing_financial_records"
    ]
    assert status["requirements"] == [
        {"id": "stock_basics", "ready": False, "count": 0},
        {"id": "daily_quotes", "ready": True, "count": 20},
        {"id": "financial_records", "ready": False, "count": 0},
    ]


def test_data_status_starts_independent_database_reads_concurrently():
    async def get_status_after_all_reads_start():
        probe = QueryProbe()
        database = {
            "stock_basic_info": BlockingCollection(3_000, None, probe, "basics"),
            "stock_daily_quotes": BlockingCollection(
                1_000, {"trade_date": "2024-06-28"}, probe, "quotes"
            ),
            "stock_financial_data": BlockingCollection(
                500, {"ann_date": "2024-06-20"}, probe, "financials"
            ),
        }
        task = asyncio.create_task(DataSnapshotService(database).get_data_status())
        try:
            await asyncio.wait_for(probe.all_started.wait(), timeout=1)
            assert probe.started == {
                "basics_count",
                "quotes_latest",
                "quotes_count",
                "financials_latest",
                "financials_count",
            }
        finally:
            probe.release.set()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(get_status_after_all_reads_start())
