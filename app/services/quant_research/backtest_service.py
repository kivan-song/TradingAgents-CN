from datetime import date
from typing import Iterable


class BacktestService:
    @staticmethod
    def next_execution_date(signal_date: date, trading_days: Iterable[date]) -> date | None:
        return next((day for day in trading_days if day > signal_date), None)

    @staticmethod
    def target_quantity(target_value: float, execution_price: float) -> int:
        if execution_price <= 0:
            raise ValueError("execution_price must be positive")
        return int(target_value // execution_price // 100) * 100
