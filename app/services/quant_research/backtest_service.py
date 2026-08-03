from datetime import date
from typing import Iterable

from app.models.quant_research import RebalanceFrequency

class BacktestService:
    @staticmethod
    def next_execution_date(signal_date: date, trading_days: Iterable[date]) -> date | None:
        return next((day for day in trading_days if day > signal_date), None)

    @staticmethod
    def should_rebalance(
        session: date,
        trading_days: Iterable[date],
        frequency: RebalanceFrequency,
    ) -> bool:
        sessions = sorted(set(trading_days))
        if session not in sessions:
            return False
        if frequency is RebalanceFrequency.MONTHLY:
            return session == next(
                day
                for day in sessions
                if day.year == session.year and day.month == session.month
            )

        session_week = session.isocalendar()[:2]
        return session == next(
            day for day in sessions if day.isocalendar()[:2] == session_week
        )

    @staticmethod
    def target_quantity(target_value: float, execution_price: float) -> int:
        if execution_price <= 0:
            raise ValueError("execution_price must be positive")
        return int(target_value // execution_price // 100) * 100

    def build_rebalance_orders(
        self,
        current_positions: dict[str, int],
        target_codes: Iterable[str],
        execution_prices: dict[str, float],
        portfolio_value: float,
    ) -> list[dict]:
        """Build deterministic sell-first, equal-weight rebalance orders."""
        targets = sorted(set(target_codes))
        if not targets:
            return [
                {
                    "side": "sell",
                    "code": code,
                    "quantity": quantity,
                    "price": execution_prices[code],
                }
                for code, quantity in sorted(current_positions.items())
                if quantity > 0
            ]

        target_value = portfolio_value / len(targets)
        target_quantities = {
            code: self.target_quantity(target_value, execution_prices[code])
            for code in targets
        }
        sell_orders: list[dict] = []
        buy_orders: list[dict] = []
        for code in sorted(set(current_positions) | set(targets)):
            current_quantity = current_positions.get(code, 0)
            target_quantity = target_quantities.get(code, 0)
            difference = target_quantity - current_quantity
            if difference < 0:
                sell_orders.append(
                    {
                        "side": "sell",
                        "code": code,
                        "quantity": -difference,
                        "price": execution_prices[code],
                    }
                )
            elif difference > 0:
                buy_orders.append(
                    {
                        "side": "buy",
                        "code": code,
                        "quantity": difference,
                        "price": execution_prices[code],
                    }
                )
        return sell_orders + buy_orders
