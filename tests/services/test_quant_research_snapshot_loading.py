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

    def find(self, *_args, **_kwargs):
        return FakeCursor(self.records)

    def aggregate(self, _pipeline):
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
