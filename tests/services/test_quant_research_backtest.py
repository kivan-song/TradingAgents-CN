from datetime import date

from app.services.quant_research.backtest_service import BacktestService


def test_backtest_uses_next_trading_day_and_rounds_buy_orders_to_lots():
    service = BacktestService()

    assert service.next_execution_date(
        date(2024, 1, 31),
        [date(2024, 1, 31), date(2024, 2, 1), date(2024, 2, 2)],
    ) == date(2024, 2, 1)
    assert service.target_quantity(target_value=10_550, execution_price=10.2) == 1_000
