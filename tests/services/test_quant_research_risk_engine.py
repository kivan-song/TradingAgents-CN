from __future__ import annotations

from datetime import date, timedelta
from fractions import Fraction
from math import isfinite

import pytest

from app.services.quant_research.risk_engine import (
    DrawdownGuard,
    RiskDecision,
    combine_exposures,
    market_exposure,
    volatility_exposure,
)


def test_market_exposure_returns_risk_off_when_annualized_volatility_reaches_threshold():
    decision = market_exposure([100.0, 105.0] * 60)

    assert decision.exposure == 0.0
    assert decision.reason == "market_risk_off"
    assert decision.diagnostics["annualized_volatility"] >= 0.35


def test_market_exposure_returns_defensive_before_cautious_when_close_is_below_ma120():
    decision = market_exposure([100.0] * 100 + [105.0] * 19 + [100.0])

    assert decision.exposure == 0.3
    assert decision.reason == "market_defensive"
    assert decision.diagnostics["close"] <= decision.diagnostics["ma120"]
    assert decision.diagnostics["ma20"] > decision.diagnostics["ma120"]


def test_market_exposure_returns_cautious_when_short_average_is_not_above_long_average():
    decision = market_exposure([100.0] * 100 + [99.0] * 19 + [100.0])

    assert decision.exposure == 0.6
    assert decision.reason == "market_cautious"
    assert decision.diagnostics["close"] > decision.diagnostics["ma120"]
    assert decision.diagnostics["ma20"] <= decision.diagnostics["ma120"]


def test_market_exposure_returns_normal_when_close_and_short_average_are_above_ma120():
    decision = market_exposure([100.0] * 100 + [101.0] * 20)

    assert decision.exposure == 1.0
    assert decision.reason == "market_normal"


def test_market_exposure_keeps_constant_low_volatility_prices_in_defensive_branch():
    decision = market_exposure([100.0] * 120)

    assert decision.exposure == 0.3
    assert decision.reason == "market_defensive"
    assert decision.diagnostics["annualized_volatility"] == 0.0
    assert all(isfinite(value) for value in decision.diagnostics.values())


def test_market_exposure_returns_cautious_during_120_day_warmup():
    decision = market_exposure([100.0] * 119)

    assert decision.exposure == 0.6
    assert decision.reason == "benchmark_warmup"
    assert decision.diagnostics == {"sample_size": 119}


def test_market_exposure_gives_risk_off_priority_to_bearish_trend_over_defensive_branch():
    decision = market_exposure([120.0] * 100 + [100.0] * 20)

    assert decision.exposure == 0.0
    assert decision.reason == "market_risk_off"
    assert decision.diagnostics["close"] < decision.diagnostics["ma120"]
    assert decision.diagnostics["ma20"] < decision.diagnostics["ma120"]


@pytest.mark.parametrize("closes", [[0.0] * 120, [float("nan")] * 120, [float("inf")] * 120, [100.0] * 119 + ["invalid"]])
def test_market_exposure_rejects_non_positive_or_non_finite_closes(closes):
    with pytest.raises(ValueError, match="index_closes_invalid"):
        market_exposure(closes)


@pytest.mark.parametrize("closes", [[True] * 120, [False] * 120])
def test_market_exposure_rejects_boolean_closes(closes):
    with pytest.raises(ValueError, match="index_closes_invalid"):
        market_exposure(closes)


def test_market_exposure_rejects_extreme_finite_closes_that_overflow_returns():
    with pytest.raises(ValueError, match="index_closes_invalid"):
        market_exposure([1e-320, 1e308] * 60)


def test_drawdown_guard_triggers_each_limit_at_exact_threshold():
    guard = DrawdownGuard()
    start = date(2024, 1, 2)

    assert guard.update(start, 100.0, 1.0).exposure == 1.0
    assert guard.update(start + timedelta(days=1), 97.5, 1.0).exposure == 0.6
    assert guard.update(start + timedelta(days=2), 96.5, 1.0).exposure == 0.3
    decision = guard.update(start + timedelta(days=3), 95.5, 1.0)

    assert decision.exposure == 0.0
    assert decision.reason == "drawdown_stop"
    assert decision.diagnostics["drawdown"] == pytest.approx(-0.045)


def test_drawdown_guard_records_first_equity_as_recent_low_on_initialization():
    guard = DrawdownGuard()
    trade_date = date(2024, 1, 2)

    decision = guard.update(trade_date, 100.0, 1.0)

    assert decision.diagnostics["recent_low_date"] == trade_date


def test_drawdown_guard_resets_recent_low_date_when_equity_makes_new_high():
    guard = DrawdownGuard()
    start = date(2024, 1, 2)
    guard.update(start, 100.0, 1.0)
    guard.update(start + timedelta(days=1), 97.0, 1.0)

    decision = guard.update(start + timedelta(days=2), 101.0, 1.0)

    assert decision.diagnostics["recent_low_date"] == start + timedelta(days=2)


def test_drawdown_guard_observes_five_days_then_recovers_one_tier_after_three_days_without_new_low():
    guard = DrawdownGuard()
    start = date(2024, 1, 2)
    guard.update(start, 100.0, 1.0)
    assert guard.update(start + timedelta(days=1), 95.5, 1.0).exposure == 0.0

    for offset in range(2, 7):
        decision = guard.update(start + timedelta(days=offset), 96.0, 1.0)
        assert decision.exposure == 0.0
        assert decision.reason == "drawdown_observation"

    assert guard.update(start + timedelta(days=7), 96.0, 1.0).exposure == 0.0
    assert guard.update(start + timedelta(days=8), 96.0, 1.0).exposure == 0.0
    decision = guard.update(start + timedelta(days=9), 96.0, 1.0)

    assert decision.exposure == 0.3
    assert decision.reason == "drawdown_recovery"


def test_drawdown_guard_does_not_recover_when_risk_exit_is_blocked():
    guard = DrawdownGuard()
    start = date(2024, 1, 2)
    guard.update(start, 100.0, 1.0)
    guard.update(start + timedelta(days=1), 95.5, 1.0)
    for offset in range(2, 10):
        guard.update(start + timedelta(days=offset), 96.0, 1.0)

    assert guard.update(start + timedelta(days=10), 96.0, 1.0).exposure == 0.3
    decision = guard.update(start + timedelta(days=11), 98.0, 1.0, blocked_sell=True)

    assert decision.exposure == 0.3
    assert decision.reason == "drawdown_recovery_blocked_sell"
    assert decision.diagnostics["blocked_sell"] is True


def test_drawdown_guard_never_recovers_above_market_exposure():
    guard = DrawdownGuard()
    start = date(2024, 1, 2)
    guard.update(start, 100.0, 1.0)
    guard.update(start + timedelta(days=1), 95.5, 1.0)
    for offset in range(2, 10):
        guard.update(start + timedelta(days=offset), 96.0, 1.0)

    guard.update(start + timedelta(days=10), 98.0, 1.0)
    guard.update(start + timedelta(days=11), 98.0, 1.0)
    decision = guard.update(start + timedelta(days=12), 98.0, 0.2)

    assert decision.exposure == 0.2
    assert decision.diagnostics["guard_exposure"] == 0.6


def test_volatility_exposure_uses_twenty_day_window_and_rounds_sixteen_percent_to_half():
    daily_amplitude = 0.16 / (252**0.5)
    decision = volatility_exposure([daily_amplitude, -daily_amplitude] * 10)

    assert decision.exposure == 0.5
    assert decision.reason == "volatility_target"
    assert decision.diagnostics["sample_size"] == 20
    assert decision.diagnostics["annualized_volatility"] == pytest.approx(0.16)


def test_volatility_exposure_uses_cautious_level_before_fifteen_valid_samples():
    decision = volatility_exposure([0.01] * 14)

    assert decision.exposure == 0.6
    assert decision.reason == "volatility_warmup"
    assert decision.diagnostics == {"sample_size": 14, "min_samples": 15}


def test_volatility_exposure_keeps_only_latest_twenty_returns():
    daily_amplitude = 0.16 / (252**0.5)
    decision = volatility_exposure([0.0] * 5 + [daily_amplitude, -daily_amplitude] * 10)

    assert decision.exposure == 0.5
    assert decision.diagnostics["sample_size"] == 20


def test_combine_exposures_returns_lowest_exposure_and_all_reasons_and_diagnostics():
    decision = combine_exposures(
        RiskDecision(0.6, "market_cautious", {"ma20": 99.0}),
        RiskDecision(0.3, "drawdown_recovery", {"drawdown": -0.04}),
        RiskDecision(0.5, "volatility_target", {"annualized_volatility": 0.16}),
    )

    assert decision.exposure == 0.3
    assert decision.reason == "market_cautious|drawdown_recovery|volatility_target"
    assert decision.diagnostics["components"][1] == {
        "reason": "drawdown_recovery",
        "exposure": 0.3,
        "diagnostics": {"drawdown": -0.04},
    }


@pytest.mark.parametrize(
    ("trade_date", "equity", "market_exposure"),
    [
        ("2024-01-02", 100.0, 1.0),
        (date(2024, 1, 2), float("nan"), 1.0),
        (date(2024, 1, 2), 100.0, float("inf")),
        (date(2024, 1, 2), 100.0, True),
        (date(2024, 1, 2), Fraction(10**1000, 1), 1.0),
    ],
)
def test_drawdown_guard_rejects_invalid_dates_and_numbers(trade_date, equity, market_exposure):
    with pytest.raises(ValueError, match="drawdown_input_invalid"):
        DrawdownGuard().update(trade_date, equity, market_exposure)


@pytest.mark.parametrize("returns", [[float("nan")] * 15, [True] * 15])
def test_volatility_exposure_rejects_invalid_returns(returns):
    with pytest.raises(ValueError, match="returns_invalid"):
        volatility_exposure(returns)
