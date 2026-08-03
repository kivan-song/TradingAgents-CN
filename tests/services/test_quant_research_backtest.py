from datetime import date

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
