import asyncio
from datetime import date, timedelta

from app.services.quant_research.data_snapshot_service import DataSnapshotService


class FakeCursor:
    def __init__(self, records):
        self.records = records

    async def to_list(self, _length):
        return self.records


class FakeCollection:
    def __init__(self, records):
        self.records = records
        self.find_calls = []
        self.aggregate_pipeline = None
        self.aggregate_kwargs = None

    def find(self, *args, **kwargs):
        self.find_calls.append((args, kwargs))
        return FakeCursor(self.records)

    def aggregate(self, pipeline, **kwargs):
        self.aggregate_pipeline = pipeline
        self.aggregate_kwargs = kwargs
        return FakeCursor(self.records)


def test_load_snapshot_reads_stored_records_and_normalizes_compact_financial_dates():
    signal_date = date(2024, 3, 1)
    quotes = [
        {
            "symbol": "600000",
            "trade_date": (signal_date - timedelta(days=60 - index)).isoformat(),
            "close": float(index + 1),
            "pe": 10.0,
            "pb": 1.2,
        }
        for index in range(61)
    ]
    database = {
        "stock_basic_info": FakeCollection([
            {"code": "600000", "name": "浦发银行", "list_date": "1999-11-10"}
        ]),
        "stock_daily_quotes": FakeCollection(quotes),
        "stock_financial_data": FakeCollection([
            {"symbol": "600000", "ann_date": "20240220", "roe": 8.0, "n_cashflow_act": 200.0, "net_income": 100.0}
        ]),
    }

    securities, exclusions = asyncio.run(
        DataSnapshotService(database).load_snapshot(signal_date)
    )

    assert exclusions == {}
    assert securities[0]["code"] == "600000"
    assert securities[0]["roe"] == 8.0


def test_load_snapshot_reads_quote_history_without_a_database_sort():
    signal_date = date(2024, 3, 1)
    quotes = FakeCollection([])
    database = {
        "stock_basic_info": FakeCollection([]),
        "stock_daily_quotes": quotes,
        "stock_financial_data": FakeCollection([]),
    }

    asyncio.run(DataSnapshotService(database).load_snapshot(signal_date))

    assert quotes.aggregate_pipeline is None
    assert quotes.find_calls == [
        (
            (
                {
                    "period": "daily",
                    "data_source": "tushare",
                    "trade_date": {
                        "$gte": "2023-09-03",
                        "$lte": "2024-03-01",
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
            ),
            {},
        )
    ]


def test_load_snapshot_limits_financial_query_to_known_fields_and_signal_date():
    signal_date = date(2024, 3, 1)
    financials = FakeCollection([])
    database = {
        "stock_basic_info": FakeCollection([]),
        "stock_daily_quotes": FakeCollection([]),
        "stock_financial_data": financials,
    }

    asyncio.run(DataSnapshotService(database).load_snapshot(signal_date))

    assert financials.find_calls == [
        (
            (
                {
                    "$or": [
                        {
                            "ann_date": {
                                "$regex": r"^\d{4}-\d{2}-\d{2}$",
                                "$lte": "2024-03-01",
                            }
                        },
                        {
                            "ann_date": {
                                "$regex": r"^\d{8}$",
                                "$lte": "20240301",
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
            ),
            {},
        )
    ]
