from datetime import date
from math import isfinite, sqrt
from statistics import pstdev
from typing import Iterable

from app.models.quant_research import RebalanceFrequency

class BacktestService:
    def run(
        self,
        trading_days: Iterable[date],
        rebalance_targets: dict[date, list[str]],
        prices_by_date: dict[date, dict[str, dict]],
        initial_cash: float,
        cost_rules: dict[str, float],
        corporate_action_mode: str = "qfq_total_return_chain_v1",
    ) -> dict:
        """以原始开盘价成交、原始收盘价估值的确定性回测闭环。"""
        if corporate_action_mode == "unadjusted_raw_price":
            return self._run_raw(
                trading_days,
                rebalance_targets,
                prices_by_date,
                initial_cash,
                cost_rules,
            )
        if corporate_action_mode != "qfq_total_return_chain_v1":
            raise ValueError(f"unsupported_corporate_action_mode:{corporate_action_mode}")
        sessions = sorted(set(trading_days))
        if initial_cash <= 0:
            raise ValueError("initial_cash must be positive")

        pending_signals = sorted(rebalance_targets.items())
        pending_targets: list[str] | None = None
        next_signal_index = 0

        cash = float(initial_cash)
        positions: dict[str, int] = {}
        fills: list[dict] = []
        rejections: list[dict] = []
        equity_curve: list[dict] = []
        position_measurement_values: dict[str, float] = {}
        last_qfq_closes: dict[str, float] = {}
        corporate_action_adjustment = 0.0
        corporate_action_adjustments: list[dict] = []

        for session in sessions:
            daily_prices = prices_by_date.get(session, {})
            for code in positions:
                qfq_close = self._required_qfq_close(daily_prices, code)
                previous_qfq_close = last_qfq_closes.get(code)
                if previous_qfq_close is None:
                    raise ValueError(f"missing_or_invalid_qfq_close:{code}")
                position_measurement_values[code] *= qfq_close / previous_qfq_close
                last_qfq_closes[code] = qfq_close
            while (
                next_signal_index < len(pending_signals)
                and pending_signals[next_signal_index][0] < session
            ):
                pending_targets = list(pending_signals[next_signal_index][1])
                next_signal_index += 1

            targets = pending_targets
            execution_prices: dict[str, float] = {}
            session_fills: list[dict] = []
            required_codes = set(positions) | set(targets or [])
            if targets is not None and not all(
                self._has_valid_raw_price(daily_prices, code, "raw_open")
                for code in required_codes
            ):
                targets = None
            if targets is not None:
                execution_codes = sorted(set(positions) | set(targets))
                execution_prices = {
                    code: self._required_raw_price(daily_prices, code, "raw_open")
                    for code in execution_codes
                }
                portfolio_value = cash + sum(
                    quantity * execution_prices[code]
                    for code, quantity in positions.items()
                )
                orders = self.build_rebalance_orders(
                    positions, targets, execution_prices, portfolio_value
                )
                pre_trade_positions = dict(positions)
                execution_result = self.execute_orders(
                    cash, positions, orders, cost_rules
                )
                cash = execution_result["cash"]
                positions = execution_result["positions"]
                session_fills = execution_result["fills"]
                fills.extend([{**fill, "execution_date": session} for fill in session_fills])
                for fill in session_fills:
                    code = fill["code"]
                    if fill["side"] == "sell":
                        pre_trade_quantity = pre_trade_positions[code]
                        released_measurement_value = (
                            position_measurement_values[code]
                            * fill["quantity"]
                            / pre_trade_quantity
                        )
                        position_measurement_values[code] -= released_measurement_value
                        raw_sell_notional = fill["quantity"] * fill["price"]
                        adjustment = released_measurement_value - raw_sell_notional
                        corporate_action_adjustment += adjustment
                        corporate_action_adjustments.append(
                            {
                                "trade_date": session,
                                "code": code,
                                "quantity": fill["quantity"],
                                "raw_sell_notional": round(raw_sell_notional, 2),
                                "released_measurement_value": round(
                                    released_measurement_value, 2
                                ),
                                "adjustment": round(adjustment, 2),
                            }
                        )
                        if positions.get(code, 0) == 0:
                            del position_measurement_values[code]
                            del last_qfq_closes[code]
                    else:
                        position_measurement_values[code] = (
                            position_measurement_values.get(code, 0.0)
                            + fill["quantity"] * fill["price"]
                        )
                        last_qfq_closes[code] = self._required_qfq_close(
                            daily_prices, code
                        )
                rejections.extend(
                    [
                        {**rejection, "execution_date": session}
                        for rejection in execution_result["rejections"]
                    ]
                )
                pending_targets = None

            if positions or session_fills:
                close_value = sum(position_measurement_values.values())
                equity_curve.append(
                    {
                        "trade_date": session,
                        "cash": round(cash, 2),
                        "position_value": round(close_value, 2),
                        "corporate_action_adjustment": round(
                            corporate_action_adjustment, 2
                        ),
                        "equity": round(
                            cash + close_value + corporate_action_adjustment, 2
                        ),
                    }
                )

        if pending_targets is not None:
            final_prices = prices_by_date.get(sessions[-1], {}) if sessions else {}
            required_codes = set(positions) | set(pending_targets)
            missing_code = next(
                (
                    code
                    for code in sorted(required_codes)
                    if not self._has_valid_raw_price(final_prices, code, "raw_open")
                ),
                None,
            )
            if missing_code is not None:
                raise ValueError(f"missing_or_invalid_raw_open:{missing_code}")

        return {
            "cash": round(cash, 2),
            "positions": positions,
            "fills": fills,
            "rejections": rejections,
            "equity_curve": equity_curve,
            "corporate_action_adjustments": corporate_action_adjustments,
            "metrics": self._build_metrics(initial_cash, equity_curve, fills),
        }

    def _run_raw(
        self,
        trading_days: Iterable[date],
        rebalance_targets: dict[date, list[str]],
        prices_by_date: dict[date, dict[str, dict]],
        initial_cash: float,
        cost_rules: dict[str, float],
    ) -> dict:
        """兼容存量原始价格定义，绝不依赖前复权账本。"""
        sessions = sorted(set(trading_days))
        if initial_cash <= 0:
            raise ValueError("initial_cash must be positive")

        pending_signals = sorted(rebalance_targets.items())
        pending_targets: list[str] | None = None
        next_signal_index = 0
        cash = float(initial_cash)
        positions: dict[str, int] = {}
        fills: list[dict] = []
        rejections: list[dict] = []
        equity_curve: list[dict] = []
        last_raw_closes: dict[str, float] = {}

        for session in sessions:
            daily_prices = prices_by_date.get(session, {})
            for code, daily_price in daily_prices.items():
                try:
                    raw_close = float(daily_price.get("raw_close"))
                except (TypeError, ValueError):
                    continue
                if raw_close > 0:
                    last_raw_closes[code] = raw_close
            while (
                next_signal_index < len(pending_signals)
                and pending_signals[next_signal_index][0] < session
            ):
                pending_targets = list(pending_signals[next_signal_index][1])
                next_signal_index += 1

            targets = pending_targets
            required_codes = set(positions) | set(targets or [])
            if targets is not None and not all(
                self._has_valid_raw_price(daily_prices, code, "raw_open")
                for code in required_codes
            ):
                targets = None
            if targets is not None:
                execution_codes = sorted(set(positions) | set(targets))
                execution_prices = {
                    code: self._required_raw_price(daily_prices, code, "raw_open")
                    for code in execution_codes
                }
                portfolio_value = cash + sum(
                    quantity * execution_prices[code]
                    for code, quantity in positions.items()
                )
                orders = self.build_rebalance_orders(
                    positions, targets, execution_prices, portfolio_value
                )
                execution_result = self.execute_orders(
                    cash, positions, orders, cost_rules
                )
                cash = execution_result["cash"]
                positions = execution_result["positions"]
                fills.extend(
                    [{**fill, "execution_date": session} for fill in execution_result["fills"]]
                )
                rejections.extend(
                    [
                        {**rejection, "execution_date": session}
                        for rejection in execution_result["rejections"]
                    ]
                )
                pending_targets = None

            if positions:
                close_value = sum(
                    quantity * self._close_price_with_carry_forward(
                        daily_prices, code, last_raw_closes
                    )
                    for code, quantity in positions.items()
                )
                equity_curve.append(
                    {"trade_date": session, "equity": round(cash + close_value, 2)}
                )

        if pending_targets is not None:
            final_prices = prices_by_date.get(sessions[-1], {}) if sessions else {}
            required_codes = set(positions) | set(pending_targets)
            missing_code = next(
                (
                    code
                    for code in sorted(required_codes)
                    if not self._has_valid_raw_price(final_prices, code, "raw_open")
                ),
                None,
            )
            if missing_code is not None:
                raise ValueError(f"missing_or_invalid_raw_open:{missing_code}")

        return {
            "cash": round(cash, 2),
            "positions": positions,
            "fills": fills,
            "rejections": rejections,
            "equity_curve": equity_curve,
            "metrics": self._build_metrics(initial_cash, equity_curve, fills),
        }

    @staticmethod
    def _build_metrics(
        initial_cash: float, equity_curve: list[dict], fills: list[dict]
    ) -> dict:
        final_equity = equity_curve[-1]["equity"] if equity_curve else initial_cash
        cumulative_return = final_equity / initial_cash - 1
        equities = [initial_cash, *[item["equity"] for item in equity_curve]]
        daily_returns = [
            equities[index] / equities[index - 1] - 1
            for index in range(1, len(equities))
            if equities[index - 1] > 0
        ]
        peak = initial_cash
        max_drawdown = 0.0
        for equity in equities:
            peak = max(peak, equity)
            max_drawdown = min(max_drawdown, equity / peak - 1)
        annualized_volatility = (
            pstdev(daily_returns) * sqrt(252) if len(daily_returns) > 1 else 0.0
        )
        mean_daily_return = (
            sum(daily_returns) / len(daily_returns) if daily_returns else 0.0
        )
        sharpe = (
            mean_daily_return / pstdev(daily_returns) * sqrt(252)
            if len(daily_returns) > 1 and pstdev(daily_returns) > 0
            else 0.0
        )
        monthly_last_equity: dict[str, float] = {}
        for point in equity_curve:
            monthly_last_equity[point["trade_date"].strftime("%Y-%m")] = point["equity"]
        monthly_returns = []
        previous_equity = initial_cash
        for month, equity in sorted(monthly_last_equity.items()):
            monthly_returns.append({"month": month, "return": equity / previous_equity - 1})
            previous_equity = equity
        annualized_return = (
            (1 + cumulative_return) ** (252 / len(daily_returns)) - 1
            if daily_returns and cumulative_return > -1
            else 0.0
        )
        total_notional = sum(fill["quantity"] * fill["price"] for fill in fills)
        return {
            "cumulative_return": round(cumulative_return, 8),
            "annualized_return": round(annualized_return, 8),
            "max_drawdown": round(max_drawdown, 8),
            "annualized_volatility": round(annualized_volatility, 8),
            "sharpe_ratio": round(sharpe, 8),
            "monthly_returns": monthly_returns,
            "monthly_win_rate": round(
                sum(item["return"] > 0 for item in monthly_returns)
                / len(monthly_returns),
                8,
            ) if monthly_returns else 0.0,
            "worst_five_months": sorted(monthly_returns, key=lambda item: item["return"])[:5],
            "turnover": round(total_notional / initial_cash, 8),
            "transaction_cost": round(sum(fill["cost"] for fill in fills), 2),
            "fill_count": len(fills),
        }

    @staticmethod
    def _required_raw_price(
        daily_prices: dict[str, dict], code: str, field: str
    ) -> float:
        value = daily_prices.get(code, {}).get(field)
        try:
            price = float(value)
        except (TypeError, ValueError):
            price = 0.0
        if price <= 0:
            raise ValueError(f"missing_or_invalid_{field}:{code}")
        return price

    @staticmethod
    def _has_valid_raw_price(daily_prices: dict[str, dict], code: str, field: str) -> bool:
        try:
            return float(daily_prices.get(code, {}).get(field)) > 0
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _required_qfq_close(daily_prices: dict[str, dict], code: str) -> float:
        try:
            qfq_close = float(daily_prices.get(code, {}).get("qfq_close"))
        except (TypeError, ValueError, OverflowError):
            qfq_close = 0.0
        if not isfinite(qfq_close) or qfq_close <= 0:
            raise ValueError(f"missing_or_invalid_qfq_close:{code}")
        return qfq_close

    @classmethod
    def _close_price_with_carry_forward(
        cls,
        daily_prices: dict[str, dict],
        code: str,
        last_raw_closes: dict[str, float],
    ) -> float:
        try:
            raw_close = float(daily_prices.get(code, {}).get("raw_close"))
        except (TypeError, ValueError):
            raw_close = 0.0
        if raw_close > 0:
            return raw_close
        carried_close = last_raw_closes.get(code)
        if carried_close is not None and carried_close > 0:
            return carried_close
        raise ValueError(f"missing_or_invalid_raw_close:{code}")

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
