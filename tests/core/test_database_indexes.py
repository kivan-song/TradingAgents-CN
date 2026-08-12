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


def test_database_indexes_supports_querying_backtest_tasks_by_research_run():
    backtests = FakeCollection()
    database = {
        "stock_basic_info": FakeCollection(),
        "market_quotes": FakeCollection(),
        "stock_daily_quotes": FakeCollection(),
        "stock_financial_data": FakeCollection(),
        "quant_research_runs": FakeCollection(),
        "quant_research_factor_snapshots": FakeCollection(),
        "quant_research_backtests": backtests,
    }

    asyncio.run(create_database_indexes(database))

    assert ([('backtest_id', 1)], {'unique': True}) in backtests.indexes
    assert [("research_run_id", 1), ("created_at", -1)] in [
        keys for keys, _kwargs in backtests.indexes
    ]
    assert [("research_run_id", 1), ("status", 1)] in [
        keys for keys, _kwargs in backtests.indexes
    ]
    assert (
        [("research_run_id", 1)],
        {
            "unique": True,
            "partialFilterExpression": {"status": {"$in": ["queued", "running"]}},
        },
    ) in backtests.indexes


def test_database_indexes_creates_unique_benchmark_index_quote_key():
    benchmark_quotes = FakeCollection()
    database = {
        "stock_basic_info": FakeCollection(),
        "market_quotes": FakeCollection(),
        "stock_daily_quotes": FakeCollection(),
        "stock_financial_data": FakeCollection(),
        "quant_research_runs": FakeCollection(),
        "quant_research_factor_snapshots": FakeCollection(),
        "quant_research_backtests": FakeCollection(),
        "quant_research_benchmark_quotes": benchmark_quotes,
    }

    asyncio.run(create_database_indexes(database))

    assert ([('index_code', 1), ('trade_date', 1)], {'unique': True}) in benchmark_quotes.indexes
