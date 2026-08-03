from app.models.quant_research import BacktestRequest, RebalanceFrequency


def test_backtest_request_uses_monthly_top_30_research_defaults():
    request = BacktestRequest(start_date="2022-01-01", end_date="2024-12-31")

    assert request.frequency is RebalanceFrequency.MONTHLY
    assert request.top_n == 30
