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

    @staticmethod
    def transaction_cost(side: str, notional: float, rules: dict[str, float]) -> float:
        if side not in {"buy", "sell"}:
            raise ValueError("side must be buy or sell")
        if notional < 0:
            raise ValueError("notional must not be negative")
        commission = max(
            notional * rules.get("rate", 0.0), rules.get("min", 0.0)
        )
        if side == "sell":
            commission += notional * rules.get("stamp_duty_rate", 0.0)
        return round(commission, 2)

    def execute_orders(
        self,
        cash: float,
        positions: dict[str, int],
        orders: Iterable[dict],
        cost_rules: dict[str, float],
    ) -> dict:
        """Apply a rebalance batch with sell-first execution and explicit rejections."""
        updated_cash = cash
        updated_positions = dict(positions)
        fills: list[dict] = []
        rejections: list[dict] = []
        ordered_orders = sorted(orders, key=lambda order: order["side"] != "sell")

        for order in ordered_orders:
            side = order["side"]
            code = order["code"]
            quantity = order["quantity"]
            price = order["price"]
            notional = quantity * price
            cost = self.transaction_cost(side, notional, cost_rules)
            if side == "sell":
                if updated_positions.get(code, 0) < quantity:
                    rejections.append({"code": code, "reason": "insufficient_position"})
                    continue
                updated_positions[code] -= quantity
                if updated_positions[code] == 0:
                    del updated_positions[code]
                updated_cash = round(updated_cash + notional - cost, 2)
            elif side == "buy":
                if updated_cash < notional + cost:
                    rejections.append({"code": code, "reason": "insufficient_cash"})
                    continue
                updated_cash = round(updated_cash - notional - cost, 2)
                updated_positions[code] = updated_positions.get(code, 0) + quantity
            else:
                raise ValueError("side must be buy or sell")
            fills.append({**order, "cost": cost})

        return {
            "cash": updated_cash,
            "positions": updated_positions,
            "fills": fills,
            "rejections": rejections,
        }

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
