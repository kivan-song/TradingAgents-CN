import asyncio
from datetime import date

import pytest

from app.services.quant_research.benchmark_index_service import BenchmarkIndexService


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, key, direction):
        return FakeCursor(sorted(self.documents, key=lambda document: document[key], reverse=direction < 0))

    async def to_list(self, _length):
        return list(self.documents)


class FakeBenchmarkCollection:
    def __init__(self, documents=None):
        self.documents = documents or []
        self.operations = []

    async def bulk_write(self, operations, ordered=False):
        self.operations.extend(operations)
        for operation in operations:
            key = operation._filter
            document = next((item for item in self.documents if all(item.get(name) == value for name, value in key.items())), None)
            if document is None:
                document = dict(key)
                self.documents.append(document)
            document.update(operation._doc["$set"])

    def find(self, query, projection=None):
        start = query["trade_date"]["$gte"]
        end = query["trade_date"]["$lte"]
        return FakeCursor(
            [
                {key: value for key, value in document.items() if key != "_id"}
                for document in self.documents
                if document["index_code"] == query["index_code"] and start <= document["trade_date"] <= end
            ]
        )


async def _index_rows(_start_date, _end_date, _index_code):
    return [
        {"trade_date": "20240103", "close": "3500.5"},
        {"trade_date": date(2024, 1, 2), "close": 3490},
        {"trade_date": "2024-01-04", "close": float("nan")},
    ]


async def _trading_days(_start_date, _end_date, _index_code):
    return ["2024-01-02", "2024-01-03"]


def test_sync_normalizes_quotes_upserts_and_returns_stable_version_summary():
    collection = FakeBenchmarkCollection()
    service = BenchmarkIndexService(
        database={"quant_research_benchmark_quotes": collection},
        fetch_index_quotes=_index_rows,
        fetch_trading_days=_trading_days,
    )

    first = asyncio.run(service.sync(date(2024, 1, 2), date(2024, 1, 4)))
    second = asyncio.run(service.sync("2024-01-02", "2024-01-04"))

    assert first["index_code"] == "000300.SH"
    assert first["first_trade_date"] == "2024-01-02"
    assert first["last_trade_date"] == "2024-01-03"
    assert first["record_count"] == 2
    assert first["content_hash"] == second["content_hash"]
    assert [(operation._filter, operation._upsert) for operation in collection.operations[:2]] == [
        ({"index_code": "000300.SH", "trade_date": "2024-01-02"}, True),
        ({"index_code": "000300.SH", "trade_date": "2024-01-03"}, True),
    ]
    assert collection.documents == [
        {
            "index_code": "000300.SH",
            "trade_date": "2024-01-02",
            "close": 3490.0,
            "source": "tushare",
            "updated_at": collection.documents[0]["updated_at"],
        },
        {
            "index_code": "000300.SH",
            "trade_date": "2024-01-03",
            "close": 3500.5,
            "source": "tushare",
            "updated_at": collection.documents[1]["updated_at"],
        },
    ]


def test_load_verified_rejects_incomplete_index_history():
    collection = FakeBenchmarkCollection(
        [
            {"index_code": "000300.SH", "trade_date": "2024-01-02", "close": 3490.0},
            {"index_code": "000300.SH", "trade_date": "2024-01-05", "close": 3510.0},
        ]
    )

    async def expected_days(_start_date, _end_date, _index_code):
        return ["2024-01-02", "2024-01-03", "2024-01-05"]

    service = BenchmarkIndexService(
        database={"quant_research_benchmark_quotes": collection},
        fetch_trading_days=expected_days,
    )

    with pytest.raises(ValueError, match="benchmark_data_incomplete:000300.SH"):
        asyncio.run(service.load_verified(date(2024, 1, 1), date(2024, 1, 5)))


def test_load_verified_returns_only_complete_verified_index_quotes():
    collection = FakeBenchmarkCollection(
        [
            {"index_code": "000300.SH", "trade_date": "2024-01-02", "close": 3490.0},
            {"index_code": "000300.SH", "trade_date": "2024-01-03", "close": 3500.0},
        ]
    )
    service = BenchmarkIndexService(
        database={"quant_research_benchmark_quotes": collection},
        fetch_trading_days=_trading_days,
    )

    assert asyncio.run(service.load_verified("20240102", "2024-01-03")) == [
        {"index_code": "000300.SH", "trade_date": "2024-01-02", "close": 3490.0},
        {"index_code": "000300.SH", "trade_date": "2024-01-03", "close": 3500.0},
    ]


def test_tushare_connection_failure_is_exposed_as_controlled_benchmark_error(monkeypatch):
    async def unavailable(_index_code):
        raise ConnectionError("Tushare 不可用")

    monkeypatch.setattr(BenchmarkIndexService, "_tushare_provider", unavailable)

    with pytest.raises(RuntimeError, match="benchmark_data_fetch_failed:000300.SH"):
        asyncio.run(
            BenchmarkIndexService._fetch_tushare_index_quotes(
                "2024-01-02", "2024-01-03", "000300.SH"
            )
        )
