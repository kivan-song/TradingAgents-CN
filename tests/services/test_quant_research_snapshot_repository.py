import asyncio
from datetime import date

import pytest

from app.services.quant_research.snapshot_repository import SnapshotRepository


class FakeResult:
    def __init__(self, *, matched_count=0, upserted_id=None):
        self.matched_count = matched_count
        self.upserted_id = upserted_id


class FakeCollection:
    def __init__(self):
        self.documents = []
        self.indexes = []
        self.last_cursor = None

    async def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))

    async def insert_one(self, document):
        self.documents.append(dict(document))
        return FakeResult(upserted_id=document.get("run_id", "inserted"))

    async def update_one(self, query, update, upsert=False):
        for document in self.documents:
            if all(document.get(key) == value for key, value in query.items()):
                document.update(update["$set"])
                return FakeResult(matched_count=1)
        if upsert:
            self.documents.append({**query, **update["$set"]})
            return FakeResult(upserted_id="upserted")
        return FakeResult()

    async def distinct(self, field, query):
        return sorted(
            {
                document[field]
                for document in self.documents
                if all(document.get(key) == value for key, value in query.items())
            }
        )

    def find(self, query):
        documents = [
            dict(document)
            for document in self.documents
            if all(document.get(key) == value for key, value in query.items())
        ]
        self.last_cursor = FakeCursor(documents)
        return self.last_cursor


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, field, direction):
        self.documents.sort(key=lambda document: document[field], reverse=direction < 0)
        return self

    def limit(self, value):
        self.documents = self.documents[:value]
        self.limit_value = value
        return self

    async def to_list(self, length=None):
        return self.documents if length is None else self.documents[:length]


class FakeDatabase(dict):
    def __missing__(self, key):
        collection = FakeCollection()
        self[key] = collection
        return collection


def test_snapshots_keep_same_symbol_isolated_by_data_version():
    async def scenario():
        repository = SnapshotRepository(FakeDatabase())
        common = {
            "strategy_version": "strategy-v1",
            "signal_trade_date": date(2024, 1, 31),
            "planned_execution_date": date(2024, 2, 1),
            "symbol": "600000.SH",
            "universe_mode": "all_a_share",
            "rank": 1,
            "factor_scores": {"quality": 0.8},
        }

        await repository.upsert_snapshots(
            [{**common, "data_version": "data-v1"}, {**common, "data_version": "data-v2"}]
        )

        assert await repository.get_ranked_snapshot(
            "strategy-v1", "data-v1", date(2024, 1, 31)
        ) == [{**common, "data_version": "data-v1", "research_source": "tushare"}]
        assert await repository.get_ranked_snapshot(
            "strategy-v1", "data-v2", date(2024, 1, 31)
        ) == [{**common, "data_version": "data-v2", "research_source": "tushare"}]

    asyncio.run(scenario())


def test_experiment_snapshot_insert_never_overwrites_an_existing_snapshot():
    async def scenario():
        database = FakeDatabase()
        repository = SnapshotRepository(database)
        snapshot = {
            "experiment_id": "experiment-1",
            "strategy_version": "strategy-v1",
            "data_version": "data-v1",
            "signal_trade_date": date(2024, 1, 31),
            "planned_execution_date": date(2024, 2, 1),
            "symbol": "600000.SH",
            "universe_mode": "all_a_share",
            "rank": 1,
            "factor_scores": {"quality": 0.8},
        }

        await repository.insert_experiment_snapshots([snapshot])
        with pytest.raises(ValueError, match="immutable_snapshot_exists"):
            await repository.insert_experiment_snapshots([{**snapshot, "rank": 2}])

        assert database["quant_research_factor_snapshots"].documents[0]["rank"] == 1

    asyncio.run(scenario())


def test_ranked_snapshot_is_returned_in_ascending_rank_order():
    async def scenario():
        repository = SnapshotRepository(FakeDatabase())
        base = {
            "strategy_version": "strategy-v1",
            "data_version": "data-v1",
            "signal_trade_date": date(2024, 1, 31),
            "planned_execution_date": date(2024, 2, 1),
            "universe_mode": "all_a_share",
            "factor_scores": {"quality": 0.8},
        }

        await repository.upsert_snapshots(
            [
                {**base, "symbol": "600001.SH", "rank": 2},
                {**base, "symbol": "600000.SH", "rank": 1},
            ]
        )

        snapshots = await repository.get_ranked_snapshot(
            "strategy-v1", "data-v1", date(2024, 1, 31)
        )

        assert [snapshot["rank"] for snapshot in snapshots] == [1, 2]

    asyncio.run(scenario())


def test_ranked_snapshot_limit_is_pushed_down_to_the_database_cursor():
    async def scenario():
        database = FakeDatabase()
        repository = SnapshotRepository(database)
        base = {
            "strategy_version": "strategy-v1",
            "data_version": "data-v1",
            "signal_trade_date": date(2024, 1, 31),
            "planned_execution_date": date(2024, 2, 1),
            "universe_mode": "transitional",
            "factor_scores": {},
        }
        await repository.upsert_snapshots(
            [{**base, "symbol": f"60000{rank}", "rank": rank} for rank in range(1, 4)]
        )

        snapshots = await repository.get_ranked_snapshot(
            "strategy-v1", "data-v1", date(2024, 1, 31), limit=2
        )

        cursor = database["quant_research_factor_snapshots"].last_cursor
        assert cursor.limit_value == 2
        assert [snapshot["rank"] for snapshot in snapshots] == [1, 2]

    asyncio.run(scenario())


def test_snapshot_reads_exclude_records_from_non_tushare_sources():
    async def scenario():
        database = FakeDatabase()
        repository = SnapshotRepository(database)
        tushare_snapshot = {
            "strategy_version": "strategy-v1",
            "data_version": "data-v1",
            "signal_trade_date": date(2024, 1, 31),
            "planned_execution_date": date(2024, 2, 1),
            "universe_mode": "all_a_share",
            "factor_scores": {"quality": 0.8},
            "symbol": "600000.SH",
            "rank": 1,
        }
        await repository.upsert_snapshots([tushare_snapshot])
        database["quant_research_factor_snapshots"].documents.extend(
            [
                {
                    **tushare_snapshot,
                    "research_source": "akshare",
                    "signal_trade_date": date(2024, 1, 31),
                    "symbol": "600001.SH",
                    "rank": 0,
                },
                {
                    **tushare_snapshot,
                    "research_source": "akshare",
                    "signal_trade_date": date(2024, 2, 29),
                    "symbol": "600002.SH",
                },
            ]
        )

        assert await repository.list_snapshot_dates("strategy-v1", "data-v1") == [
            date(2024, 1, 31)
        ]
        snapshots = await repository.get_ranked_snapshot(
            "strategy-v1", "data-v1", date(2024, 1, 31)
        )
        assert [snapshot["symbol"] for snapshot in snapshots] == ["600000.SH"]

    asyncio.run(scenario())


def test_database_creates_versioned_snapshot_and_run_indexes():
    from app.core.database import create_database_indexes

    async def scenario():
        database = FakeDatabase()

        await create_database_indexes(database)

        snapshot_indexes = database["quant_research_factor_snapshots"].indexes
        assert ([
            ("strategy_version", 1),
            ("data_version", 1),
            ("signal_trade_date", 1),
            ("symbol", 1),
        ], {}) in snapshot_indexes
        assert ([
            ("experiment_id", 1),
            ("signal_trade_date", 1),
            ("symbol", 1),
        ], {"unique": True, "sparse": True, "name": "experiment_signal_symbol_unique"}) in snapshot_indexes
        assert ([
            ("strategy_version", 1),
            ("data_version", 1),
            ("signal_trade_date", 1),
            ("rank", 1),
        ], {}) in snapshot_indexes
        assert ([("status", 1), ("updated_at", -1)], {}) in database[
            "quant_research_runs"
        ].indexes

    asyncio.run(scenario())
