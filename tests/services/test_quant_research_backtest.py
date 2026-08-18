from datetime import date
from math import isfinite

import pytest

from app.models.quant_research import RebalanceFrequency
from app.services.quant_research.backtest_service import BacktestService
from app.services.quant_research.risk_engine import RiskDecision
import app.services.quant_research.backtest_service as backtest_module


def _benchmark_history_until(end_day: date, final_close: float) -> dict[date, dict]:
    """构造仅使用信号日及以前数据的 120 日沪深 300 历史。"""
    history = {
        date(2023, 1, 1).fromordinal(date(2023, 1, 1).toordinal() + offset): {
            "close": 100.0
        }
        for offset in range(119)
    }
    history[end_day] = {"close": final_close}
    return history


def test_backtest_按交易日回调真实计算进度():
    sessions = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    prices = {
        session: {
            "000001": {
                "raw_open": 10.0,
                "raw_close": 10.0,
                "qfq_close": 10.0,
            }
        }
        for session in sessions
    }
    progress = []

    BacktestService().run(
        trading_days=sessions,
        rebalance_targets={date(2024, 1, 1): {"000001": 1.0}},
        prices_by_date=prices,
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        progress_callback=lambda current_date, completed, total: progress.append(
            (current_date, completed, total)
        ),
    )

    assert progress == [
        (date(2024, 1, 2), 1, 3),
        (date(2024, 1, 3), 2, 3),
        (date(2024, 1, 4), 3, 3),
    ]


def test_daily_risk_signal_reduces_position_at_next_open_without_stock_rotation():
    service = BacktestService()
    sessions = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    benchmark_by_date = _benchmark_history_until(date(2024, 1, 2), 100.0)
    benchmark_by_date[date(2024, 1, 3)] = {"close": 90.0}
    benchmark_by_date[date(2024, 1, 4)] = {"close": 90.0}
    stock_prices = {
        session: {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}}
        for session in sessions
    }

    result = service.run(
        trading_days=sessions,
        rebalance_targets={date(2024, 1, 1): {"000001": 1.0}},
        prices_by_date=stock_prices,
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        benchmark_by_date=benchmark_by_date,
        risk_config={"enabled": True},
    )

    risk_fills = [fill for fill in result["fills"] if fill.get("reason") == "risk_reduction"]
    assert risk_fills[0]["execution_date"] == date(2024, 1, 3)
    assert risk_fills[0]["code"] == "000001"
    assert all(fill["code"] == "000001" for fill in risk_fills)
    assert result["positions"] == {}
    assert result["risk_decisions"][-2]["exposure"] == 0.0
    assert result["exposure_curve"][-1]["exposure"] == 0.0


def test_daily_risk_exit_records_blocked_open_and_prevents_guard_recovery():
    service = BacktestService()
    sessions = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    benchmark_by_date = _benchmark_history_until(date(2024, 1, 2), 100.0)
    benchmark_by_date[date(2024, 1, 3)] = {"close": 90.0}
    benchmark_by_date[date(2024, 1, 4)] = {"close": 110.0}
    stock_prices = {
        date(2024, 1, 2): {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}},
        date(2024, 1, 3): {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}},
        date(2024, 1, 4): {"000001": {"raw_close": 10.0, "qfq_close": 10.0}},
    }

    result = service.run(
        trading_days=sessions,
        rebalance_targets={date(2024, 1, 1): {"000001": 1.0}},
        prices_by_date=stock_prices,
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        benchmark_by_date=benchmark_by_date,
        risk_config={"enabled": True},
    )

    assert result["blocked_risk_exits"] == [
        {
            "code": "000001",
            "trade_date": date(2024, 1, 4),
            "reason": "missing_or_invalid_raw_open",
            "unfilled_notional": 30_000.0,
        }
    ]
    assert result["risk_decisions"][-1]["drawdown"]["reason"] != "drawdown_recovery"


@pytest.mark.parametrize("invalid_open", [float("inf"), float("nan"), float("-inf"), True])
def test_daily_risk_exit_blocks_invalid_open_without_non_finite_equity(invalid_open):
    sessions = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    benchmark_by_date = _benchmark_history_until(date(2024, 1, 2), 100.0)
    benchmark_by_date.update(
        {
            date(2024, 1, 3): {"close": 90.0},
            date(2024, 1, 4): {"close": 110.0},
        }
    )
    prices = {
        date(2024, 1, 2): {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}},
        date(2024, 1, 3): {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}},
        date(2024, 1, 4): {"000001": {"raw_open": invalid_open, "raw_close": 10.0, "qfq_close": 10.0}},
    }

    result = BacktestService().run(
        trading_days=sessions,
        rebalance_targets={date(2024, 1, 1): {"000001": 1.0}},
        prices_by_date=prices,
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        benchmark_by_date=benchmark_by_date,
        risk_config={"enabled": True},
    )

    assert result["blocked_risk_exits"][0]["reason"] == "missing_or_invalid_raw_open"
    assert result["risk_decisions"][-1]["drawdown"]["reason"] != "drawdown_recovery"
    assert all(isfinite(point["equity"]) for point in result["equity_curve"])


def test_risk_reduction_sells_held_stock_when_missing_candidate_open_defers_selection(monkeypatch):
    monkeypatch.setattr(
        backtest_module,
        "volatility_exposure",
        lambda *_args, **_kwargs: RiskDecision(1.0, "volatility_target"),
    )
    monkeypatch.setattr(
        backtest_module,
        "market_exposure",
        lambda closes: RiskDecision(
            1.0 if len(closes) <= 120 else 0.6,
            "market_normal" if len(closes) <= 120 else "market_cautious",
        ),
    )
    sessions = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5)]
    benchmark_by_date = _benchmark_history_until(date(2024, 1, 2), 100.0)
    benchmark_by_date.update(
        {
            date(2024, 1, 3): {"close": 100.0},
            date(2024, 1, 4): {"close": 100.0},
            date(2024, 1, 5): {"close": 100.0},
        }
    )
    prices = {
        session: {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}}
        for session in sessions
    }
    prices[date(2024, 1, 5)]["000002"] = {
        "raw_open": 10.0,
        "raw_close": 10.0,
        "qfq_close": 10.0,
    }

    result = BacktestService().run(
        trading_days=sessions,
        rebalance_targets={
            date(2024, 1, 1): {"000001": 1.0},
            date(2024, 1, 2): {"000002": 1.0},
        },
        prices_by_date=prices,
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        benchmark_by_date=benchmark_by_date,
        risk_config={"enabled": True},
    )

    assert [
        fill
        for fill in result["fills"]
        if fill["execution_date"] == date(2024, 1, 4)
    ] == [
        {
            "side": "sell",
            "code": "000001",
            "quantity": 10_000,
            "price": 10.0,
            "reason": "risk_reduction",
            "cost": 0.0,
            "execution_date": date(2024, 1, 4),
        }
    ]
    assert result["positions"] == {"000002": 6_000}
    assert result["blocked_risk_exits"] == []
    assert result["exposure_curve"][2]["exposure"] == 0.6


def _all_visible_float_values_are_finite(value):
    if isinstance(value, float):
        return isfinite(value)
    if isinstance(value, dict):
        return all(_all_visible_float_values_are_finite(item) for item in value.values())
    if isinstance(value, list):
        return all(_all_visible_float_values_are_finite(item) for item in value)
    return True


@pytest.mark.parametrize(
    ("corporate_action_mode", "risk_enabled"),
    [
        ("unadjusted_raw_price", False),
        ("qfq_total_return_chain_v1", False),
        ("unadjusted_raw_price", True),
        ("qfq_total_return_chain_v1", True),
    ],
)
@pytest.mark.parametrize("invalid_initial_cash", [float("inf"), float("nan"), True, 1e308])
def test_backtest_rejects_initial_cash_before_valuation_or_risk_drawdown(
    corporate_action_mode,
    risk_enabled,
    invalid_initial_cash,
):
    with pytest.raises(ValueError, match="initial_cash must be a finite positive amount"):
        BacktestService().run(
            trading_days=[date(2024, 1, 2)],
            rebalance_targets={},
            prices_by_date={},
            initial_cash=invalid_initial_cash,
            cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
            corporate_action_mode=corporate_action_mode,
            benchmark_by_date={date(2024, 1, 2): {"close": 100.0}},
            risk_config={"enabled": risk_enabled},
        )


@pytest.mark.parametrize("corporate_action_mode", ["unadjusted_raw_price", "qfq_total_return_chain_v1"])
def test_backtest_rejects_huge_finite_open_sell_without_non_finite_visible_values(
    corporate_action_mode,
):
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3)],
        rebalance_targets={date(2024, 1, 1): ["000001"], date(2024, 1, 2): []},
        prices_by_date={
            date(2024, 1, 2): {
                "000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}
            },
            date(2024, 1, 3): {
                "000001": {"raw_open": 1e308, "raw_close": 10.0, "qfq_close": 10.0}
            },
        },
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        corporate_action_mode=corporate_action_mode,
    )

    assert result["positions"] == {"000001": 10_000}
    assert result["cash"] == 0.0
    assert result["rejections"][-1] == {
        "code": "000001",
        "reason": "invalid_trade_notional",
        "execution_date": date(2024, 1, 3),
    }
    assert all(fill["side"] == "buy" for fill in result["fills"])
    assert _all_visible_float_values_are_finite(result)


def test_risk_reduction_rejects_huge_finite_open_without_non_finite_visible_values():
    sessions = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    benchmark_by_date = _benchmark_history_until(date(2024, 1, 2), 100.0)
    benchmark_by_date.update(
        {
            date(2024, 1, 3): {"close": 90.0},
            date(2024, 1, 4): {"close": 110.0},
        }
    )
    prices = {
        date(2024, 1, 2): {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}},
        date(2024, 1, 3): {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}},
        date(2024, 1, 4): {"000001": {"raw_open": 1e308, "raw_close": 10.0, "qfq_close": 10.0}},
    }

    result = BacktestService().run(
        trading_days=sessions,
        rebalance_targets={date(2024, 1, 1): {"000001": 1.0}},
        prices_by_date=prices,
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        benchmark_by_date=benchmark_by_date,
        risk_config={"enabled": True},
    )

    assert result["positions"] == {"000001": 3_000}
    assert result["rejections"][-1] == {
        "code": "000001",
        "reason": "invalid_trade_notional",
        "execution_date": date(2024, 1, 4),
    }
    assert result["blocked_risk_exits"][-1]["reason"] == "order_rejected:invalid_trade_notional"
    assert result["exposure_curve"][-1]["exposure"] == 0.0
    assert _all_visible_float_values_are_finite(result)


def test_blocked_risk_exit_retries_reduction_before_any_recovery(monkeypatch):
    monkeypatch.setattr(
        backtest_module,
        "volatility_exposure",
        lambda *_args, **_kwargs: RiskDecision(1.0, "volatility_target"),
    )
    monkeypatch.setattr(
        backtest_module,
        "market_exposure",
        lambda closes: RiskDecision(0.0 if len(closes) == 121 else 1.0, "market_risk_off" if len(closes) == 121 else "market_normal"),
    )
    sessions = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5)]
    benchmark_by_date = _benchmark_history_until(date(2024, 1, 2), 100.0)
    benchmark_by_date.update(
        {
            date(2024, 1, 3): {"close": 90.0},
            date(2024, 1, 4): {"close": 110.0},
            date(2024, 1, 5): {"close": 110.0},
        }
    )
    prices = {
        session: {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}}
        for session in sessions
    }
    prices[date(2024, 1, 4)] = {"000001": {"raw_close": 10.0, "qfq_close": 10.0}}

    result = BacktestService().run(
        sessions,
        {date(2024, 1, 1): {"000001": 1.0}},
        prices,
        100_000.0,
        {"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        benchmark_by_date=benchmark_by_date,
        risk_config={"enabled": True},
    )

    assert result["positions"] == {}
    assert [fill["reason"] for fill in result["fills"] if fill["execution_date"] == date(2024, 1, 5)] == ["risk_reduction"]


def test_disabled_risk_configuration_keeps_legacy_result_shape():
    arguments = {
        "trading_days": [date(2024, 1, 2), date(2024, 1, 3)],
        "rebalance_targets": {date(2024, 1, 1): ["000001"]},
        "prices_by_date": {date(2024, 1, 2): {}, date(2024, 1, 3): {"000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}}},
        "initial_cash": 10_000.0,
        "cost_rules": {"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    }

    baseline = BacktestService().run(**arguments)
    assert baseline == BacktestService().run(
        **arguments,
        benchmark_by_date={date(2024, 1, 3): {"close": 100.0}},
        risk_config={"enabled": False},
    )
    assert "average_stock_exposure" not in baseline["metrics"]


def test_backtest_uses_next_trading_day_and_rounds_buy_orders_to_lots():
    service = BacktestService()

    assert service.next_execution_date(
        date(2024, 1, 31),
        [date(2024, 1, 31), date(2024, 2, 1), date(2024, 2, 2)],
    ) == date(2024, 2, 1)
    assert service.target_quantity(target_value=10_550, execution_price=10.2) == 1_000


def test_rebalance_sells_removed_positions_before_buying_equal_weight_targets():
    orders = BacktestService().build_rebalance_orders(
        current_positions={"600000": 1_000},
        target_codes=["000001"],
        execution_prices={"600000": 9.8, "000001": 10.2},
        portfolio_value=10_550,
    )

    assert orders == [
        {"side": "sell", "code": "600000", "quantity": 1_000, "price": 9.8},
        {"side": "buy", "code": "000001", "quantity": 1_000, "price": 10.2},
    ]


def test_weighted_target_keeps_unallocated_weight_as_cash():
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3)],
        rebalance_targets={date(2024, 1, 2): {"000001": 0.12}},
        prices_by_date={
            date(2024, 1, 3): {
                "000001": {"raw_open": 10.0, "raw_close": 10.0},
            }
        },
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        corporate_action_mode="unadjusted_raw_price",
    )

    assert result["fills"] == [
        {
            "side": "buy",
            "code": "000001",
            "quantity": 1_200,
            "price": 10.0,
            "cost": 0.0,
            "execution_date": date(2024, 1, 3),
        }
    ]
    assert result["positions"] == {"000001": 1_200}
    assert result["cash"] == 88_000.0


def test_rebalance_schedule_uses_first_trading_day_of_week_or_month():
    trading_days = [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 8)]

    assert BacktestService.should_rebalance(
        date(2024, 1, 1), trading_days, RebalanceFrequency.MONTHLY
    )
    assert not BacktestService.should_rebalance(
        date(2024, 1, 2), trading_days, RebalanceFrequency.MONTHLY
    )
    assert BacktestService.should_rebalance(
        date(2024, 1, 8), trading_days, RebalanceFrequency.WEEKLY
    )


def test_transaction_cost_uses_minimum_commission_and_sell_stamp_duty():
    rules = {"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005}

    assert BacktestService.transaction_cost("buy", 10_000, rules) == 5.0
    assert BacktestService.transaction_cost("sell", 10_000, rules) == 10.0


def test_order_execution_rejects_overflowing_cost_without_non_finite_cash_or_fill():
    result = BacktestService().execute_orders(
        cash=0.0,
        positions={"000001": 1_000},
        orders=[{"side": "sell", "code": "000001", "quantity": 1_000, "price": 10.0}],
        cost_rules={"rate": 1e308, "min": 0.0, "stamp_duty_rate": 0.0},
    )

    assert result == {
        "cash": 0.0,
        "positions": {"000001": 1_000},
        "fills": [],
        "rejections": [{"code": "000001", "reason": "invalid_trade_cost"}],
    }


def test_order_execution_sells_first_and_rejects_buy_without_cash_after_costs():
    result = BacktestService().execute_orders(
        cash=0.0,
        positions={"600000": 1_000},
        orders=[
            {"side": "sell", "code": "600000", "quantity": 1_000, "price": 9.8},
            {"side": "buy", "code": "000001", "quantity": 1_000, "price": 10.2},
        ],
        cost_rules={"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005},
    )

    assert result["positions"] == {}
    assert result["cash"] == 9_790.1
    assert result["fills"] == [{"side": "sell", "code": "600000", "quantity": 1_000, "price": 9.8, "cost": 9.9}]
    assert result["rejections"] == [{"code": "000001", "reason": "insufficient_cash"}]


def test_backtest_values_cross_day_holdings_by_qfq_close_ratio_after_ex_rights():
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
        rebalance_targets={date(2024, 1, 2): ["000001"]},
        prices_by_date={
            date(2024, 1, 3): {
                "000001": {
                    "raw_open": 10.0,
                    "raw_close": 10.0,
                    "qfq_close": 5.0,
                }
            },
            date(2024, 1, 4): {
                "000001": {
                    "raw_open": 9.0,
                    "raw_close": 9.0,
                    "qfq_close": 5.0,
                }
            },
        },
        initial_cash=10_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    )

    assert result["fills"] == [
        {
            "side": "buy",
            "code": "000001",
            "quantity": 1_000,
            "price": 10.0,
            "cost": 0.0,
            "execution_date": date(2024, 1, 3),
        }
    ]
    assert result["equity_curve"] == [
        {
            "trade_date": date(2024, 1, 3),
            "cash": 0.0,
            "position_value": 10_000.0,
            "corporate_action_adjustment": 0.0,
            "equity": 10_000.0,
        },
        {
            "trade_date": date(2024, 1, 4),
            "cash": 0.0,
            "position_value": 10_000.0,
            "corporate_action_adjustment": 0.0,
            "equity": 10_000.0,
        },
    ]
    assert result["corporate_action_adjustments"] == []
    assert result["metrics"]["cumulative_return"] == 0.0
    assert result["metrics"]["turnover"] == 1.0
    assert result["metrics"]["transaction_cost"] == 0.0


@pytest.mark.parametrize("risk_enabled", [False, True])
def test_backtest_carries_forward_qfq_close_when_holding_has_no_daily_quote(risk_enabled):
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
        rebalance_targets={date(2024, 1, 2): ["600012"]},
        prices_by_date={
            date(2024, 1, 3): {
                "600012": {
                    "raw_open": 10.0,
                    "raw_close": 10.0,
                    "qfq_close": 10.0,
                }
            },
            date(2024, 1, 4): {},
        },
        initial_cash=10_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        benchmark_by_date={
            date(2024, 1, 2): {"close": 100.0},
            date(2024, 1, 3): {"close": 100.0},
            date(2024, 1, 4): {"close": 100.0},
        },
        risk_config={"enabled": risk_enabled},
    )

    assert result["equity_curve"][-1]["equity"] == 10_000.0
    assert result["positions"].get("600012", 0) > 0


def test_backtest_partial_sell_preserves_remaining_measurement_after_ex_rights():
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
        rebalance_targets={
            date(2024, 1, 2): ["000001"],
            date(2024, 1, 3): ["000001", "000002"],
        },
        prices_by_date={
            date(2024, 1, 3): {
                "000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 5.0}
            },
            date(2024, 1, 4): {
                "000001": {"raw_open": 9.0, "raw_close": 9.0, "qfq_close": 5.0},
                "000002": {"raw_open": 9.0, "raw_close": 9.0, "qfq_close": 9.0},
            },
        },
        initial_cash=10_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    )

    assert result["positions"] == {"000001": 500, "000002": 500}
    assert result["equity_curve"][-1] == {
        "trade_date": date(2024, 1, 4),
        "cash": 0.0,
        "position_value": 9_500.0,
        "corporate_action_adjustment": 500.0,
        "equity": 10_000.0,
    }
    assert result["corporate_action_adjustments"] == [
        {
            "trade_date": date(2024, 1, 4),
            "code": "000001",
            "quantity": 500,
            "raw_sell_notional": 4_500.0,
            "released_measurement_value": 5_000.0,
            "adjustment": 500.0,
        }
    ]


def test_backtest_increase_preserves_old_measurement_and_adds_new_notional():
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
        rebalance_targets={
            date(2024, 1, 2): ["000001", "000002"],
            date(2024, 1, 3): ["000001"],
        },
        prices_by_date={
            date(2024, 1, 3): {
                "000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 5.0},
                "000002": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0},
            },
            date(2024, 1, 4): {
                "000001": {"raw_open": 9.0, "raw_close": 9.0, "qfq_close": 5.0},
                "000002": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0},
            },
        },
        initial_cash=20_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    )

    assert result["positions"] == {"000001": 2_100}
    assert result["equity_curve"][-1] == {
        "trade_date": date(2024, 1, 4),
        "cash": 100.0,
        "position_value": 19_900.0,
        "corporate_action_adjustment": 0.0,
        "equity": 20_000.0,
    }


def test_backtest_full_sell_records_auditable_corporate_action_adjustment():
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
        rebalance_targets={
            date(2024, 1, 2): ["000001"],
            date(2024, 1, 3): [],
        },
        prices_by_date={
            date(2024, 1, 3): {
                "000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 5.0}
            },
            date(2024, 1, 4): {
                "000001": {"raw_open": 9.0, "raw_close": 9.0, "qfq_close": 5.0}
            },
        },
        initial_cash=10_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    )

    assert result["equity_curve"][-1] == {
        "trade_date": date(2024, 1, 4),
        "cash": 9_000.0,
        "position_value": 0.0,
        "corporate_action_adjustment": 1_000.0,
        "equity": 10_000.0,
    }
    assert result["corporate_action_adjustments"] == [
        {
            "trade_date": date(2024, 1, 4),
            "code": "000001",
            "quantity": 1_000,
            "raw_sell_notional": 9_000.0,
            "released_measurement_value": 10_000.0,
            "adjustment": 1_000.0,
        }
    ]


def test_backtest_sell_cost_reduces_equity_without_being_added_to_corporate_action_adjustment():
    prices_by_date = {
        date(2024, 1, 3): {
            "000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}
        },
        date(2024, 1, 4): {
            "000001": {"raw_open": 10.0, "raw_close": 10.0, "qfq_close": 10.0}
        },
    }
    rebalance_targets = {
        date(2024, 1, 2): ["000001"],
        date(2024, 1, 3): [],
    }

    no_cost_result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
        rebalance_targets=rebalance_targets,
        prices_by_date=prices_by_date,
        initial_cash=10_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    )
    cost_result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)],
        rebalance_targets=rebalance_targets,
        prices_by_date=prices_by_date,
        initial_cash=10_005.0,
        cost_rules={"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005},
    )

    assert no_cost_result["metrics"]["transaction_cost"] == 0.0
    assert cost_result["metrics"]["transaction_cost"] == 15.0
    assert cost_result["equity_curve"][-1]["equity"] == (
        no_cost_result["equity_curve"][-1]["equity"] - 10.0
    )
    assert cost_result["equity_curve"][-1]["corporate_action_adjustment"] == 0.0


@pytest.mark.parametrize("qfq_close", [None, float("nan"), float("inf"), float("-inf"), 0, -1])
def test_backtest_rejects_held_stock_without_valid_qfq_close(qfq_close):
    with pytest.raises(ValueError, match="missing_or_invalid_qfq_close:000001"):
        BacktestService().run(
            trading_days=[date(2024, 1, 2), date(2024, 1, 3)],
            rebalance_targets={date(2024, 1, 2): ["000001"]},
            prices_by_date={
                date(2024, 1, 3): {
                    "000001": {
                        "raw_open": 10.0,
                        "raw_close": 10.0,
                        "qfq_close": qfq_close,
                    }
                }
            },
            initial_cash=10_000.0,
            cost_rules={},
        )


def test_backtest_keeps_transaction_cost_based_on_raw_open_notional():
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3)],
        rebalance_targets={date(2024, 1, 2): ["000001"]},
        prices_by_date={
            date(2024, 1, 3): {
                "000001": {
                    "raw_open": 10.0,
                    "raw_close": 1.0,
                    "qfq_close": 5.0,
                }
            }
        },
        initial_cash=10_005.0,
        cost_rules={"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005},
    )

    assert result["fills"][0]["price"] == 10.0
    assert result["fills"][0]["cost"] == 5.0
    assert result["metrics"]["transaction_cost"] == 5.0


def test_backtest_rejects_missing_raw_execution_or_valuation_price():
    with pytest.raises(ValueError, match="missing_or_invalid_raw_open:000001"):
        BacktestService().run(
            trading_days=[date(2024, 1, 2), date(2024, 1, 3)],
            rebalance_targets={date(2024, 1, 2): ["000001"]},
            prices_by_date={date(2024, 1, 3): {"000001": {"qfq_open": 10.0}}},
            initial_cash=10_000.0,
            cost_rules={},
        )


@pytest.mark.parametrize("invalid_open", [float("inf"), float("nan"), float("-inf"), True])
def test_backtest_rejects_invalid_raw_open_at_regular_execution(invalid_open):
    with pytest.raises(ValueError, match="missing_or_invalid_raw_open:000001"):
        BacktestService().run(
            trading_days=[date(2024, 1, 2), date(2024, 1, 3)],
            rebalance_targets={date(2024, 1, 2): ["000001"]},
            prices_by_date={
                date(2024, 1, 3): {
                    "000001": {
                        "raw_open": invalid_open,
                        "raw_close": 10.0,
                        "qfq_close": 10.0,
                    }
                }
            },
            initial_cash=10_000.0,
            cost_rules={},
        )


def test_backtest_carries_forward_last_close_for_held_stock_without_daily_quote():
    result = BacktestService().run(
        trading_days=[date(2022, 4, 11), date(2022, 4, 15), date(2022, 4, 18)],
        rebalance_targets={date(2022, 4, 8): ["600403"]},
        prices_by_date={
            date(2022, 4, 11): {
                "600403": {"raw_open": 6.07, "raw_close": 6.16, "qfq_close": 6.16}
            },
            date(2022, 4, 15): {"600403": {"qfq_close": 6.16}},
            date(2022, 4, 18): {
                "600403": {"raw_open": 6.2, "raw_close": 6.3, "qfq_close": 6.3}
            },
        },
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    )

    assert result["equity_curve"][1]["equity"] == result["equity_curve"][0]["equity"]


@pytest.mark.parametrize("invalid_raw_close", [float("inf"), float("nan"), float("-inf"), True])
def test_raw_price_backtest_carries_forward_valid_close_for_invalid_held_close(invalid_raw_close):
    result = BacktestService().run(
        trading_days=[date(2024, 1, 2), date(2024, 1, 3)],
        rebalance_targets={date(2024, 1, 1): ["000001"]},
        prices_by_date={
            date(2024, 1, 2): {
                "000001": {"raw_open": 10.0, "raw_close": 10.0},
            },
            date(2024, 1, 3): {
                "000001": {"raw_close": invalid_raw_close},
            },
        },
        initial_cash=10_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
        corporate_action_mode="unadjusted_raw_price",
    )

    assert [point["equity"] for point in result["equity_curve"]] == [10_000.0, 10_000.0]
    assert all(isfinite(point["equity"]) for point in result["equity_curve"])


def test_raw_price_backtest_rejects_infinite_close_without_valid_carry_forward():
    with pytest.raises(ValueError, match="missing_or_invalid_raw_close:000001"):
        BacktestService().run(
            trading_days=[date(2024, 1, 2)],
            rebalance_targets={date(2024, 1, 1): ["000001"]},
            prices_by_date={
                date(2024, 1, 2): {
                    "000001": {"raw_open": 10.0, "raw_close": float("inf")},
                },
            },
            initial_cash=10_000.0,
            cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
            corporate_action_mode="unadjusted_raw_price",
        )


def test_backtest_defers_rebalance_until_all_target_stocks_have_open_prices():
    result = BacktestService().run(
        trading_days=[date(2022, 4, 18), date(2022, 4, 25), date(2022, 4, 29)],
        rebalance_targets={date(2022, 4, 15): ["600449"]},
        prices_by_date={
            date(2022, 4, 18): {},
            date(2022, 4, 25): {},
            date(2022, 4, 29): {
                "600449": {"raw_open": 14.96, "raw_close": 13.04, "qfq_close": 13.04}
            },
        },
        initial_cash=100_000.0,
        cost_rules={"rate": 0.0, "min": 0.0, "stamp_duty_rate": 0.0},
    )

    assert result["fills"][0]["execution_date"] == date(2022, 4, 29)
