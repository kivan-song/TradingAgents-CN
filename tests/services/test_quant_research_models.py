from app.models.quant_research import BacktestRequest, RebalanceFrequency


def test_backtest_request_uses_weekly_top_10_defensive_defaults():
    request = BacktestRequest(start_date="2022-01-01", end_date="2024-12-31")

    assert request.frequency is RebalanceFrequency.WEEKLY
    assert request.top_n == 10


def test_backtest_request_accepts_explicit_monthly_top_30_legacy_values():
    request = BacktestRequest(
        start_date="2022-01-01",
        end_date="2024-12-31",
        frequency=RebalanceFrequency.MONTHLY,
        top_n=30,
    )

    assert request.frequency is RebalanceFrequency.MONTHLY
    assert request.top_n == 30
