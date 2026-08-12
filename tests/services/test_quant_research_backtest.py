from datetime import date

import pytest

from app.models.quant_research import RebalanceFrequency
from app.services.quant_research.backtest_service import BacktestService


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
