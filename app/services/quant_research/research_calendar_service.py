"""依据传入的开市日生成研究调仓计划。"""

from dataclasses import dataclass
from datetime import date
from typing import Iterable

from app.models.quant_research import RebalanceFrequency


@dataclass(frozen=True)
class RebalancePlan:
    """一次调仓的信号日与计划成交日。"""

    signal_date: date
    execution_date: date


class ResearchCalendarService:
    """只使用由 tushare 提供的开市日历规划调仓。"""

    research_source = "tushare"

    def __init__(self, trading_days: Iterable[date]):
        self._trading_days = tuple(sorted(set(trading_days)))

    def plan_rebalances(
        self,
        start_date: date,
        end_date: date,
        frequency: RebalanceFrequency | str,
    ) -> list[RebalancePlan]:
        """为每个完整信号日安排其后的首个开市日成交。"""
        if start_date > end_date:
            raise ValueError("start_date must not be after end_date")

        rebalance_frequency = RebalanceFrequency(frequency)
        period_end_days = self._last_open_day_by_period(
            self._trading_days, rebalance_frequency
        )
        candidates = [
            day for day in period_end_days if start_date <= day <= end_date
        ]
        plans: list[RebalancePlan] = []
        for signal_date in candidates:
            execution_date = next(
                (day for day in self._trading_days if day > signal_date), None
            )
            if execution_date is not None:
                plans.append(RebalancePlan(signal_date, execution_date))
        return plans

    @staticmethod
    def _last_open_day_by_period(
        trading_days: Iterable[date], frequency: RebalanceFrequency
    ) -> list[date]:
        periods: dict[tuple[int, ...], date] = {}
        for trading_day in trading_days:
            if frequency is RebalanceFrequency.MONTHLY:
                key = (trading_day.year, trading_day.month)
            else:
                iso_year, iso_week, _ = trading_day.isocalendar()
                key = (iso_year, iso_week)
            periods[key] = trading_day
        return list(periods.values())
