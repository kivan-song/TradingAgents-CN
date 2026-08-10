import asyncio
from datetime import date

from app.services.quant_research.backtest_run_service import BacktestRunService


class CursorThatRequiresBatchIteration:
    def __init__(self, rows):
        self.rows = rows
        self.batch_size_value = None

    def batch_size(self, value):
        self.batch_size_value = value
        return self

    async def to_list(self, _limit):
        raise AssertionError("行情读取不得调用无限制 to_list")

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for row in self.rows:
            yield row


class QuotesCollection:
    def __init__(self, cursor):
        self.cursor = cursor

    def find(self, _query, _projection):
        return self.cursor


def test_load_market_data_consumes_cursor_in_batches():
    cursor = CursorThatRequiresBatchIteration(
        [
            {
                "trade_date": "2024-01-02",
                "code": "600000.SH",
                "raw_open": 10,
                "raw_close": 10.5,
                "updated_at": "2024-02-01T00:00:00+00:00",
            },
            {
                "trade_date": "2024-01-03",
                "symbol": "000001.SZ",
                "raw_open": 11,
                "raw_close": 11.5,
                "updated_at": "2024-02-02T00:00:00+00:00",
            },
        ]
    )
    service = BacktestRunService(
        {
            "stock_daily_quotes": QuotesCollection(cursor),
            "quant_research_runs": None,
            "quant_research_factor_snapshots": None,
            "quant_research_backtests": None,
        }
    )

    trading_days, prices, version = asyncio.run(
        service._load_market_data(date(2024, 1, 1), date(2024, 1, 31))
    )

    assert cursor.batch_size_value > 0
    assert trading_days == [date(2024, 1, 2), date(2024, 1, 3)]
    assert prices[date(2024, 1, 2)]["600000"]["raw_close"] == 10.5
    assert prices[date(2024, 1, 3)]["000001"]["raw_open"] == 11
    assert version == {
        "status": "verified",
        "source": "tushare",
        "covered_start": "2024-01-01",
        "covered_end": "2024-01-31",
        "maximum_updated_at": "2024-02-02T00:00:00+00:00",
    }

