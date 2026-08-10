import asyncio

from app.core.database import create_database_indexes


class FakeCollection:
    def __init__(self):
        self.indexes = []

    async def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))


def test_database_indexes_supports_candidate_snapshot_quote_sorting():
    quotes = FakeCollection()
    financials = FakeCollection()
    database = {
        "stock_basic_info": FakeCollection(),
        "market_quotes": FakeCollection(),
        "stock_daily_quotes": quotes,
        "stock_financial_data": financials,
    }

    asyncio.run(create_database_indexes(database))

    assert [("period", 1), ("trade_date", 1)] in [keys for keys, _kwargs in quotes.indexes]
    assert [
        ("period", 1),
        ("data_source", 1),
        ("trade_date", 1),
    ] in [keys for keys, _kwargs in quotes.indexes]
    assert [("trade_date", -1)] in [keys for keys, _kwargs in quotes.indexes]
    assert [("ann_date", -1)] in [keys for keys, _kwargs in financials.indexes]
    assert [("ann_date_key", 1), ("symbol", 1)] in [keys for keys, _kwargs in financials.indexes]
