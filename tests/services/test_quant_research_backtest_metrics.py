from datetime import date
from math import isfinite

import pytest

from app.services.quant_research.backtest_metrics import build_backtest_metrics


def test_metrics_report_cost_risk_and_turnover_diagnostics_from_hand_calculated_curve():
    metrics = build_backtest_metrics(
        initial_cash=100.0,
        equity_curve=[
            {"trade_date": date(2024, 1, 2), "equity": 100.0},
            {"trade_date": date(2024, 1, 3), "equity": 110.0},
            {"trade_date": date(2024, 1, 4), "equity": 104.5},
        ],
        fills=[{"side": "buy", "quantity": 1, "price": 100.0, "cost": 1.0}],
    )

    assert metrics["cumulative_return"] == pytest.approx(0.045)
    assert metrics["net_return"] == pytest.approx(0.045)
    assert metrics["gross_return"] == pytest.approx(0.055)
    assert metrics["transaction_cost"] == 1.0
    assert metrics["cost_to_gross_profit"] == pytest.approx(1 / 5.5)
    assert metrics["max_drawdown"] == pytest.approx(-0.05)
    assert metrics["max_drawdown_duration"] == 1
    assert metrics["turnover"] == 1.0
    assert metrics["two_sided_turnover"] == 1.0
    assert metrics["annualized_turnover"] == 84.0
    assert metrics["monthly_returns"] == [{"month": "2024-01", "return": 0.045}]
    assert metrics["yearly_returns"] == [{"year": "2024", "return": 0.045}]
    assert metrics["fill_count"] == 1
    assert metrics["annualized_return"] == pytest.approx((1.045 ** (252 / 3)) - 1)
    assert metrics["annualized_volatility"] > 0
    assert metrics["sharpe_ratio"] > 0
    assert metrics["sortino_ratio"] > 0
    assert metrics["calmar_ratio"] > 0


def test_metrics_keep_all_floats_finite_for_short_or_non_positive_equity_curves():
    metrics = build_backtest_metrics(
        initial_cash=0.0,
        equity_curve=[
            {"trade_date": date(2024, 1, 2), "equity": -10.0},
            {"trade_date": date(2024, 1, 3), "equity": float("nan")},
        ],
        fills=[{"quantity": 1, "price": float("inf"), "cost": float("nan")}],
    )

    assert metrics["cumulative_return"] == 0.0
    assert metrics["annualized_return"] == 0.0
    assert metrics["annualized_volatility"] == 0.0
    assert metrics["sharpe_ratio"] == 0.0
    assert metrics["sortino_ratio"] == 0.0
    assert metrics["calmar_ratio"] == 0.0
    assert metrics["turnover"] == 0.0
    assert metrics["transaction_cost"] == 0.0
    assert all(isfinite(value) for value in metrics.values() if isinstance(value, float))
