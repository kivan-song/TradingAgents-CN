from datetime import date
from math import isfinite
from sys import float_info
from collections.abc import Callable, Iterable, Mapping

from app.models.quant_research import RebalanceFrequency
from app.services.quant_research.backtest_metrics import build_backtest_metrics
from app.services.quant_research.risk_engine import (
    DrawdownGuard,
    combine_exposures,
    market_exposure,
    volatility_exposure,
)

class BacktestService:
    def run(
        self,
        trading_days: Iterable[date],
        rebalance_targets: dict[date, Iterable[str] | Mapping[str, float]],
        prices_by_date: dict[date, dict[str, dict]],
        initial_cash: float,
        cost_rules: dict[str, float],
        corporate_action_mode: str = "qfq_total_return_chain_v1",
        benchmark_by_date: dict[date, dict] | None = None,
        risk_config: object | None = None,
        progress_callback: Callable[[date, int, int], None] | None = None,
    ) -> dict:
        """以原始开盘价成交、原始收盘价估值的确定性回测闭环。"""
        if progress_callback is None:
            progress_callback = getattr(self, "progress_callback", None)
        initial_cash = self._validated_initial_cash(initial_cash)
        if self._risk_enabled(risk_config):
            if corporate_action_mode != "qfq_total_return_chain_v1":
                raise ValueError("risk_requires_total_return_definition")
            return self._run_with_risk(
                trading_days,
                rebalance_targets,
                prices_by_date,
                initial_cash,
                cost_rules,
                benchmark_by_date,
                risk_config,
                progress_callback,
            )
        if corporate_action_mode == "unadjusted_raw_price":
            return self._run_raw(
                trading_days,
                rebalance_targets,
                prices_by_date,
                initial_cash,
                cost_rules,
                progress_callback,
            )
        if corporate_action_mode != "qfq_total_return_chain_v1":
            raise ValueError(f"unsupported_corporate_action_mode:{corporate_action_mode}")
        sessions = sorted(set(trading_days))
        if initial_cash <= 0:
            raise ValueError("initial_cash must be positive")

        pending_signals = sorted(rebalance_targets.items())
        pending_targets: Iterable[str] | Mapping[str, float] | None = None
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

        total_sessions = len(sessions)
        for completed_sessions, session in enumerate(sessions, start=1):
            daily_prices = prices_by_date.get(session, {})
            for code in positions:
                qfq_close = self._qfq_close_with_carry_forward(
                    daily_prices, code, last_qfq_closes
                )
                previous_qfq_close = last_qfq_closes.get(code)
                if previous_qfq_close is None:
                    raise ValueError(f"missing_or_invalid_qfq_close:{code}")
                position_measurement_values[code] *= qfq_close / previous_qfq_close
                last_qfq_closes[code] = qfq_close
            while (
                next_signal_index < len(pending_signals)
                and pending_signals[next_signal_index][0] < session
            ):
                pending_targets = pending_signals[next_signal_index][1]
                next_signal_index += 1

            targets = pending_targets
            execution_prices: dict[str, float] = {}
            session_fills: list[dict] = []
            required_codes = set(positions) | self._target_codes(targets)
            if targets is not None and not all(
                self._has_valid_raw_price(daily_prices, code, "raw_open")
                for code in required_codes
            ):
                targets = None
            if targets is not None:
                execution_codes = sorted(set(positions) | self._target_codes(targets))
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

            self._report_progress(
                progress_callback, session, completed_sessions, total_sessions
            )

        if pending_targets is not None:
            final_prices = prices_by_date.get(sessions[-1], {}) if sessions else {}
            required_codes = set(positions) | self._target_codes(pending_targets)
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
            "metrics": build_backtest_metrics(initial_cash, equity_curve, fills),
        }

    def _run_with_risk(
        self,
        trading_days: Iterable[date],
        rebalance_targets: dict[date, Iterable[str] | Mapping[str, float]],
        prices_by_date: dict[date, dict[str, dict]],
        initial_cash: float,
        cost_rules: dict[str, float],
        benchmark_by_date: dict[date, dict] | None,
        risk_config: object | None,
        progress_callback: Callable[[date, int, int], None] | None = None,
    ) -> dict:
        """按收盘信号、次日原始开盘价执行的前复权风险控制账本。"""
        sessions = sorted(set(trading_days))
        if initial_cash <= 0:
            raise ValueError("initial_cash must be positive")
        benchmark_quotes = self._validated_benchmark_quotes(benchmark_by_date)
        pending_signals = sorted(rebalance_targets.items())
        selection_target: Iterable[str] | Mapping[str, float] | None = None
        selection_due = False
        next_signal_index = 0
        pending_risk_exposure = 1.0
        applied_risk_exposure = 1.0
        cash = float(initial_cash)
        positions: dict[str, int] = {}
        fills: list[dict] = []
        rejections: list[dict] = []
        equity_curve: list[dict] = []
        position_measurement_values: dict[str, float] = {}
        last_qfq_closes: dict[str, float] = {}
        corporate_action_adjustment = 0.0
        corporate_action_adjustments: list[dict] = []
        risk_decisions: list[dict] = []
        exposure_curve: list[dict] = []
        blocked_risk_exits: list[dict] = []
        blocked_risk_exit_latched = False
        equity_returns: list[float] = []
        previous_equity = float(initial_cash)
        guard = DrawdownGuard()

        total_sessions = len(sessions)
        for completed_sessions, session in enumerate(sessions, start=1):
            daily_prices = prices_by_date.get(session, {})
            for code in positions:
                qfq_close = self._qfq_close_with_carry_forward(
                    daily_prices, code, last_qfq_closes
                )
                previous_qfq_close = last_qfq_closes.get(code)
                if previous_qfq_close is None:
                    raise ValueError(f"missing_or_invalid_qfq_close:{code}")
                position_measurement_values[code] *= qfq_close / previous_qfq_close
                last_qfq_closes[code] = qfq_close

            while (
                next_signal_index < len(pending_signals)
                and pending_signals[next_signal_index][0] < session
            ):
                selection_target = pending_signals[next_signal_index][1]
                selection_due = True
                next_signal_index += 1

            risk_change = (
                selection_target is not None
                and abs(pending_risk_exposure - applied_risk_exposure) > 1e-12
            )
            if selection_due or risk_change:
                target = self._scale_target_weights(selection_target, pending_risk_exposure)
                required_codes = set(positions) | self._target_codes(target)
                missing_open_codes = [
                    code
                    for code in sorted(required_codes)
                    if not self._has_valid_raw_price(daily_prices, code, "raw_open")
                ]
                risk_reduction = (
                    risk_change and pending_risk_exposure < applied_risk_exposure
                )
                missing_held_open_codes = [
                    code for code in missing_open_codes if code in positions
                ]
                if missing_open_codes and risk_reduction:
                    for code in missing_held_open_codes:
                        blocked_risk_exits.append(
                            {
                                "code": code,
                                "trade_date": session,
                                "reason": "missing_or_invalid_raw_open",
                                "unfilled_notional": round(
                                    position_measurement_values.get(code, 0.0), 2
                                ),
                            }
                        )
                        blocked_risk_exit_latched = True
                    execution_target = {
                        code: weight
                        for code, weight in target.items()
                        if code in positions
                        and self._has_valid_raw_price(daily_prices, code, "raw_open")
                    }
                    execution_codes = {
                        code
                        for code in positions
                        if self._has_valid_raw_price(daily_prices, code, "raw_open")
                    }
                elif missing_open_codes:
                    execution_target = None
                    execution_codes = set()
                else:
                    execution_target = target
                    execution_codes = required_codes

                if execution_target is not None and execution_codes:
                    execution_prices = {
                        code: self._required_raw_price(daily_prices, code, "raw_open")
                        for code in sorted(execution_codes)
                    }
                    portfolio_value = cash + sum(
                        quantity * execution_prices[code]
                        for code, quantity in positions.items()
                        if code in execution_prices
                    )
                    orders = self.build_rebalance_orders(
                        {
                            code: quantity
                            for code, quantity in positions.items()
                            if code in execution_prices
                        },
                        execution_target,
                        execution_prices,
                        portfolio_value,
                    )
                    order_reason = (
                        "risk_reduction"
                        if risk_reduction
                        else "risk_recovery"
                        if risk_change
                        else "selection_rebalance"
                    )
                    orders = [{**order, "reason": order_reason} for order in orders]
                    pre_trade_positions = dict(positions)
                    execution_result = self.execute_orders(cash, positions, orders, cost_rules)
                    cash = execution_result["cash"]
                    positions = execution_result["positions"]
                    session_fills = execution_result["fills"]
                    fills.extend([{**fill, "execution_date": session} for fill in session_fills])
                    self._apply_qfq_fills(
                        session_fills,
                        session,
                        daily_prices,
                        positions,
                        pre_trade_positions,
                        position_measurement_values,
                        last_qfq_closes,
                        corporate_action_adjustments,
                        corporate_action_adjustment,
                    )
                    corporate_action_adjustment = self._corporate_adjustment_total(
                        corporate_action_adjustments
                    )
                    session_rejections = execution_result["rejections"]
                    rejections.extend(
                        [{**rejection, "execution_date": session} for rejection in session_rejections]
                    )
                    if risk_reduction:
                        filled_sells = {
                            (fill["code"], fill["quantity"])
                            for fill in session_fills
                            if fill["side"] == "sell"
                        }
                        rejection_reason_by_code = {
                            item["code"]: item["reason"] for item in session_rejections
                        }
                        for order in orders:
                            if order["side"] != "sell" or (order["code"], order["quantity"]) in filled_sells:
                                continue
                            blocked_risk_exits.append(
                                {
                                    "code": order["code"],
                                    "trade_date": session,
                                    "reason": f"order_rejected:{rejection_reason_by_code.get(order['code'], 'unknown')}",
                                    "unfilled_notional": round(
                                        self._finite_order_notional_or_measurement_value(
                                            order,
                                            position_measurement_values.get(order["code"], 0.0),
                                        ),
                                        2,
                                    ),
                                }
                            )
                            blocked_risk_exit_latched = True
                    if not session_rejections:
                        completed_risk_reduction = risk_reduction and not missing_held_open_codes
                        if not risk_reduction or completed_risk_reduction:
                            applied_risk_exposure = pending_risk_exposure
                        if not missing_open_codes:
                            selection_due = False
                        if completed_risk_reduction:
                            blocked_risk_exit_latched = False

            close_value = sum(position_measurement_values.values())
            equity = round(cash + close_value + corporate_action_adjustment, 2)
            if previous_equity > 0:
                equity_returns.append(equity / previous_equity - 1.0)
            blocked_today = any(item["trade_date"] == session for item in blocked_risk_exits)
            market = market_exposure(self._benchmark_closes_through(benchmark_quotes, session))
            drawdown = guard.update(session, equity, market.exposure, blocked_today)
            volatility = volatility_exposure(
                equity_returns,
                target=self._risk_config_value(risk_config, "target_volatility", 0.08),
            )
            combined = combine_exposures(market, drawdown, volatility)
            if blocked_risk_exit_latched and combined.exposure > pending_risk_exposure:
                combined = type(combined)(
                    pending_risk_exposure,
                    f"{combined.reason}|blocked_risk_exit",
                    combined.diagnostics,
                )
            pending_risk_exposure = combined.exposure
            decision = {
                "trade_date": session,
                "market": self._decision_payload(market),
                "drawdown": self._decision_payload(drawdown),
                "volatility": self._decision_payload(volatility),
                "exposure": combined.exposure,
                "reason": combined.reason,
            }
            risk_decisions.append(decision)
            exposure_curve.append({"trade_date": session, "exposure": combined.exposure})
            equity_curve.append(
                {
                    "trade_date": session,
                    "cash": round(cash, 2),
                    "position_value": round(close_value, 2),
                    "corporate_action_adjustment": round(corporate_action_adjustment, 2),
                    "equity": equity,
                    "exposure": combined.exposure,
                }
            )
            previous_equity = equity
            self._report_progress(
                progress_callback, session, completed_sessions, total_sessions
            )

        if selection_due:
            final_prices = prices_by_date.get(sessions[-1], {}) if sessions else {}
            missing_code = next(
                (
                    code
                    for code in sorted(set(positions) | self._target_codes(selection_target))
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
            "risk_decisions": risk_decisions,
            "exposure_curve": exposure_curve,
            "blocked_risk_exits": blocked_risk_exits,
            "metrics": build_backtest_metrics(
                initial_cash,
                equity_curve,
                fills,
                risk_decisions=risk_decisions,
                blocked_risk_exits=blocked_risk_exits,
                rejections=rejections,
            ),
        }

    @staticmethod
    def _validated_initial_cash(initial_cash: object) -> float:
        try:
            cash = float(initial_cash)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(
                "initial_cash must be a finite positive amount with finite valuation and cost headroom"
            ) from error
        if (
            isinstance(initial_cash, bool)
            or not isfinite(cash)
            or cash <= 0
            or cash > float_info.max / 2
        ):
            raise ValueError(
                "initial_cash must be a finite positive amount with finite valuation and cost headroom"
            )
        return cash

    @staticmethod
    def _risk_enabled(risk_config: object | None) -> bool:
        if isinstance(risk_config, Mapping):
            return risk_config.get("enabled") is True
        return getattr(risk_config, "enabled", False) is True

    @staticmethod
    def _risk_config_value(risk_config: object | None, key: str, default: float) -> float:
        value = risk_config.get(key, default) if isinstance(risk_config, Mapping) else getattr(risk_config, key, default)
        return float(value)

    @staticmethod
    def _decision_payload(decision) -> dict:
        return {"exposure": decision.exposure, "reason": decision.reason, "diagnostics": decision.diagnostics}

    @staticmethod
    def _validated_benchmark_quotes(benchmark_by_date: dict[date, dict] | None) -> dict[date, float]:
        if not isinstance(benchmark_by_date, Mapping):
            raise ValueError("benchmark_data_incomplete:000300.SH")
        quotes: dict[date, float] = {}
        for trade_date, row in benchmark_by_date.items():
            try:
                close = float(row.get("close") if isinstance(row, Mapping) else row)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError("benchmark_data_incomplete:000300.SH") from error
            if not isinstance(trade_date, date) or not isfinite(close) or close <= 0:
                raise ValueError("benchmark_data_incomplete:000300.SH")
            quotes[trade_date] = close
        return quotes

    @staticmethod
    def _benchmark_closes_through(benchmark_quotes: dict[date, float], session: date) -> list[float]:
        closes = [close for trade_date, close in sorted(benchmark_quotes.items()) if trade_date <= session]
        if session not in benchmark_quotes:
            raise ValueError("benchmark_data_incomplete:000300.SH")
        return closes

    def _apply_qfq_fills(
        self,
        session_fills: list[dict],
        session: date,
        daily_prices: dict[str, dict],
        positions: dict[str, int],
        pre_trade_positions: dict[str, int],
        position_measurement_values: dict[str, float],
        last_qfq_closes: dict[str, float],
        corporate_action_adjustments: list[dict],
        corporate_action_adjustment: float,
    ) -> None:
        del corporate_action_adjustment
        for fill in session_fills:
            code = fill["code"]
            if fill["side"] == "sell":
                pre_trade_quantity = pre_trade_positions[code]
                released_measurement_value = position_measurement_values[code] * fill["quantity"] / pre_trade_quantity
                position_measurement_values[code] -= released_measurement_value
                raw_sell_notional = fill["quantity"] * fill["price"]
                corporate_action_adjustments.append(
                    {
                        "trade_date": session,
                        "code": code,
                        "quantity": fill["quantity"],
                        "raw_sell_notional": round(raw_sell_notional, 2),
                        "released_measurement_value": round(released_measurement_value, 2),
                        "adjustment": round(released_measurement_value - raw_sell_notional, 2),
                    }
                )
                if positions.get(code, 0) == 0:
                    del position_measurement_values[code]
                    del last_qfq_closes[code]
            else:
                position_measurement_values[code] = position_measurement_values.get(code, 0.0) + fill["quantity"] * fill["price"]
                last_qfq_closes[code] = self._required_qfq_close(daily_prices, code)

    @staticmethod
    def _corporate_adjustment_total(corporate_action_adjustments: list[dict]) -> float:
        return sum(float(item["adjustment"]) for item in corporate_action_adjustments)

    @classmethod
    def _scale_target_weights(
        cls,
        targets: Iterable[str] | Mapping[str, float] | None,
        exposure: float,
    ) -> dict[str, float]:
        return {code: weight * exposure for code, weight in cls._target_weights(targets or {}).items()}

    def _run_raw(
        self,
        trading_days: Iterable[date],
        rebalance_targets: dict[date, Iterable[str] | Mapping[str, float]],
        prices_by_date: dict[date, dict[str, dict]],
        initial_cash: float,
        cost_rules: dict[str, float],
        progress_callback: Callable[[date, int, int], None] | None = None,
    ) -> dict:
        """兼容存量原始价格定义，绝不依赖前复权账本。"""
        sessions = sorted(set(trading_days))
        if initial_cash <= 0:
            raise ValueError("initial_cash must be positive")

        pending_signals = sorted(rebalance_targets.items())
        pending_targets: Iterable[str] | Mapping[str, float] | None = None
        next_signal_index = 0
        cash = float(initial_cash)
        positions: dict[str, int] = {}
        fills: list[dict] = []
        rejections: list[dict] = []
        equity_curve: list[dict] = []
        last_raw_closes: dict[str, float] = {}

        total_sessions = len(sessions)
        for completed_sessions, session in enumerate(sessions, start=1):
            daily_prices = prices_by_date.get(session, {})
            for code, daily_price in daily_prices.items():
                raw_close_value = daily_price.get("raw_close")
                try:
                    raw_close = float(raw_close_value)
                except (TypeError, ValueError, OverflowError):
                    continue
                if not isinstance(raw_close_value, bool) and isfinite(raw_close) and raw_close > 0:
                    last_raw_closes[code] = raw_close
            while (
                next_signal_index < len(pending_signals)
                and pending_signals[next_signal_index][0] < session
            ):
                pending_targets = pending_signals[next_signal_index][1]
                next_signal_index += 1

            targets = pending_targets
            required_codes = set(positions) | self._target_codes(targets)
            if targets is not None and not all(
                self._has_valid_raw_price(daily_prices, code, "raw_open")
                for code in required_codes
            ):
                targets = None
            if targets is not None:
                execution_codes = sorted(set(positions) | self._target_codes(targets))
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

            self._report_progress(
                progress_callback, session, completed_sessions, total_sessions
            )

        if pending_targets is not None:
            final_prices = prices_by_date.get(sessions[-1], {}) if sessions else {}
            required_codes = set(positions) | self._target_codes(pending_targets)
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
            "metrics": build_backtest_metrics(initial_cash, equity_curve, fills),
        }

    @staticmethod
    def _report_progress(
        progress_callback: Callable[[date, int, int], None] | None,
        current_date: date,
        completed: int,
        total: int,
    ) -> None:
        if progress_callback is not None:
            progress_callback(current_date, completed, total)

    @staticmethod
    def _required_raw_price(
        daily_prices: dict[str, dict], code: str, field: str
    ) -> float:
        value = daily_prices.get(code, {}).get(field)
        try:
            price = float(value)
        except (TypeError, ValueError, OverflowError):
            price = 0.0
        if isinstance(value, bool) or not isfinite(price) or price <= 0:
            raise ValueError(f"missing_or_invalid_{field}:{code}")
        return price

    @staticmethod
    def _has_valid_raw_price(daily_prices: dict[str, dict], code: str, field: str) -> bool:
        value = daily_prices.get(code, {}).get(field)
        try:
            price = float(value)
        except (TypeError, ValueError, OverflowError):
            return False
        return not isinstance(value, bool) and isfinite(price) and price > 0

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
    def _qfq_close_with_carry_forward(
        cls,
        daily_prices: dict[str, dict],
        code: str,
        last_qfq_closes: dict[str, float],
    ) -> float:
        if code not in daily_prices:
            carried_close = last_qfq_closes.get(code)
            if carried_close is not None and isfinite(carried_close) and carried_close > 0:
                return carried_close
        return cls._required_qfq_close(daily_prices, code)

    @classmethod
    def _close_price_with_carry_forward(
        cls,
        daily_prices: dict[str, dict],
        code: str,
        last_raw_closes: dict[str, float],
    ) -> float:
        raw_close_value = daily_prices.get(code, {}).get("raw_close")
        try:
            raw_close = float(raw_close_value)
        except (TypeError, ValueError, OverflowError):
            raw_close = 0.0
        if not isinstance(raw_close_value, bool) and isfinite(raw_close) and raw_close > 0:
            return raw_close
        carried_close = last_raw_closes.get(code)
        if carried_close is not None and isfinite(carried_close) and carried_close > 0:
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
        try:
            normalized_target_value = float(target_value)
            normalized_execution_price = float(execution_price)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("target_value and execution_price must be finite") from error
        if (
            isinstance(target_value, bool)
            or isinstance(execution_price, bool)
            or not isfinite(normalized_target_value)
            or normalized_target_value < 0
            or not isfinite(normalized_execution_price)
            or normalized_execution_price <= 0
        ):
            raise ValueError("target_value and execution_price must be finite")
        shares = normalized_target_value / normalized_execution_price
        if not isfinite(shares) or shares < 0:
            raise ValueError("target_quantity must be finite")
        if normalized_execution_price <= 0:
            raise ValueError("execution_price must be positive")
        return int(shares // 100) * 100

    @staticmethod
    def transaction_cost(side: str, notional: float, rules: dict[str, float]) -> float:
        if side not in {"buy", "sell"}:
            raise ValueError("side must be buy or sell")
        try:
            normalized_notional = float(notional)
            rate = float(rules.get("rate", 0.0))
            minimum = float(rules.get("min", 0.0))
            stamp_duty_rate = float(rules.get("stamp_duty_rate", 0.0))
        except (AttributeError, TypeError, ValueError, OverflowError) as error:
            raise ValueError("invalid_trade_cost") from error
        if (
            isinstance(notional, bool)
            or not all(
                isfinite(value) and value >= 0
                for value in (normalized_notional, rate, minimum, stamp_duty_rate)
            )
        ):
            raise ValueError("invalid_trade_cost")
        commission = max(
            normalized_notional * rate, minimum
        )
        if side == "sell":
            commission += normalized_notional * stamp_duty_rate
        if not isfinite(commission):
            raise ValueError("invalid_trade_cost")
        cost = round(commission, 2)
        if not isfinite(cost):
            raise ValueError("invalid_trade_cost")
        return cost

    @staticmethod
    def _finite_order_notional_or_measurement_value(order: dict, measurement_value: float) -> float:
        try:
            notional = int(order["quantity"]) * float(order["price"])
        except (KeyError, TypeError, ValueError, OverflowError):
            notional = float("nan")
        if isfinite(notional) and notional >= 0:
            return notional
        try:
            fallback = float(measurement_value)
        except (TypeError, ValueError, OverflowError):
            fallback = 0.0
        return fallback if isfinite(fallback) and fallback >= 0 else 0.0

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
            if (
                isinstance(quantity, bool)
                or not isinstance(quantity, int)
                or quantity <= 0
            ):
                rejections.append({"code": code, "reason": "invalid_order_quantity"})
                continue
            try:
                normalized_price = float(price)
            except (TypeError, ValueError, OverflowError):
                rejections.append({"code": code, "reason": "invalid_trade_notional"})
                continue
            try:
                notional = quantity * normalized_price
            except OverflowError:
                rejections.append({"code": code, "reason": "invalid_trade_notional"})
                continue
            if (
                isinstance(price, bool)
                or not isfinite(normalized_price)
                or normalized_price <= 0
                or not isfinite(notional)
                or notional < 0
            ):
                rejections.append({"code": code, "reason": "invalid_trade_notional"})
                continue
            try:
                cost = self.transaction_cost(side, notional, cost_rules)
            except ValueError:
                rejections.append({"code": code, "reason": "invalid_trade_cost"})
                continue
            cash_change = notional + cost
            if not isfinite(cash_change):
                rejections.append({"code": code, "reason": "invalid_trade_cash"})
                continue
            if side == "sell":
                if updated_positions.get(code, 0) < quantity:
                    rejections.append({"code": code, "reason": "insufficient_position"})
                    continue
                next_cash = round(updated_cash + notional - cost, 2)
                if not isfinite(next_cash):
                    rejections.append({"code": code, "reason": "invalid_trade_cash"})
                    continue
                updated_positions[code] -= quantity
                if updated_positions[code] == 0:
                    del updated_positions[code]
                updated_cash = next_cash
            elif side == "buy":
                if updated_cash < cash_change:
                    rejections.append({"code": code, "reason": "insufficient_cash"})
                    continue
                next_cash = round(updated_cash - cash_change, 2)
                if not isfinite(next_cash):
                    rejections.append({"code": code, "reason": "invalid_trade_cash"})
                    continue
                updated_cash = next_cash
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
        target_codes: Iterable[str] | Mapping[str, float],
        execution_prices: dict[str, float],
        portfolio_value: float,
    ) -> list[dict]:
        """构建确定性的先卖后买调仓订单，兼容等权代码列表与带权目标。"""
        target_weights = self._target_weights(target_codes)
        if not target_weights:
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

        target_quantities = {
            code: self.target_quantity(
                portfolio_value * weight, execution_prices[code]
            )
            for code, weight in target_weights.items()
        }
        sell_orders: list[dict] = []
        buy_orders: list[dict] = []
        for code in sorted(set(current_positions) | set(target_weights)):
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

    @staticmethod
    def _target_codes(
        targets: Iterable[str] | Mapping[str, float] | None,
    ) -> set[str]:
        if targets is None:
            return set()
        return {str(code) for code in (targets.keys() if isinstance(targets, Mapping) else targets)}

    @classmethod
    def _target_weights(
        cls, target_codes: Iterable[str] | Mapping[str, float]
    ) -> dict[str, float]:
        if not isinstance(target_codes, Mapping):
            codes = sorted(set(target_codes))
            return {code: 1.0 / len(codes) for code in codes} if codes else {}

        weights: dict[str, float] = {}
        for code, value in target_codes.items():
            normalized_code = str(code).strip()
            try:
                weight = float(value)
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(f"invalid_target_weight:{normalized_code}") from error
            if not normalized_code or not isfinite(weight) or weight < 0:
                raise ValueError(f"invalid_target_weight:{normalized_code}")
            if weight > 0:
                weights[normalized_code] = weight
        if sum(weights.values()) > 1.0 + 1e-12:
            raise ValueError("invalid_target_weight_total")
        return dict(sorted(weights.items()))
