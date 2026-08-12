from __future__ import annotations

from math import isfinite

import pytest

from app.services.quant_research.risk_engine import market_exposure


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
