import asyncio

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


def test_data_status_reports_history_and_financial_readiness():
    database = {
        "stock_daily_quotes": FakeCollection(1_000, {"trade_date": "2024-06-28"}),
        "stock_financial_data": FakeCollection(500, {"ann_date": "2024-06-20"}),
    }

    status = asyncio.run(DataSnapshotService(database).get_data_status())

    assert status == {
        "daily_quotes_count": 1_000,
        "financial_records_count": 500,
        "latest_daily_quote_date": "2024-06-28",
        "latest_financial_announcement_date": "2024-06-20",
        "ready": True,
    }
