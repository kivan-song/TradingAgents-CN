from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, sqrt
from numbers import Real


TRADING_DAYS_PER_YEAR = 252
WARMUP_SAMPLES = 120


@dataclass(frozen=True)
class RiskDecision:
    """无外部状态依赖的市场风险仓位决策。"""

    exposure: float
    reason: str
    diagnostics: dict[str, float | int] | None = None


def market_exposure(index_closes: list[float]) -> RiskDecision:
    """根据沪深 300 收盘价给出下一交易日的市场风险仓位。"""
    closes = _validated_closes(index_closes)
    sample_size = len(closes)
    if sample_size < WARMUP_SAMPLES:
        return RiskDecision(0.6, "benchmark_warmup", {"sample_size": sample_size})

    close = closes[-1]
    ma20 = sum(closes[-20:]) / 20
    ma120 = sum(closes[-120:]) / 120
    annualized_volatility = _annualized_volatility(closes[-120:])
    diagnostics = {
        "sample_size": sample_size,
        "close": close,
        "ma20": ma20,
        "ma120": ma120,
        "annualized_volatility": annualized_volatility,
    }

    if (close < ma120 and ma20 < ma120) or annualized_volatility >= 0.35:
        return RiskDecision(0.0, "market_risk_off", diagnostics)
    if close <= ma120:
        return RiskDecision(0.3, "market_defensive", diagnostics)
    if ma20 <= ma120 or annualized_volatility >= 0.25:
        return RiskDecision(0.6, "market_cautious", diagnostics)
    return RiskDecision(1.0, "market_normal", diagnostics)


def _validated_closes(index_closes: list[float]) -> list[float]:
    closes: list[float] = []
    for value in index_closes:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError("index_closes_invalid")
        try:
            close = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("index_closes_invalid") from exc
        if not isfinite(close) or close <= 0:
            raise ValueError("index_closes_invalid")
        closes.append(close)
    return closes


def _annualized_volatility(closes: list[float]) -> float:
    returns: list[float] = []
    for previous, current in zip(closes, closes[1:]):
        try:
            daily_return = current / previous - 1
        except OverflowError as exc:
            raise ValueError("index_closes_invalid") from exc
        if not isfinite(daily_return):
            raise ValueError("index_closes_invalid")
        returns.append(daily_return)

    if len(returns) < 2:
        return 0.0

    scale = max(abs(daily_return) for daily_return in returns)
    if not isfinite(scale):
        raise ValueError("index_closes_invalid")
    if scale == 0:
        return 0.0

    scaled_returns = [daily_return / scale for daily_return in returns]
    if not all(isfinite(daily_return) for daily_return in scaled_returns):
        raise ValueError("index_closes_invalid")

    mean = sum(scaled_returns) / len(scaled_returns)
    if not isfinite(mean):
        raise ValueError("index_closes_invalid")

    squared_deviation_sum = 0.0
    for daily_return in scaled_returns:
        squared_deviation = (daily_return - mean) ** 2
        squared_deviation_sum += squared_deviation
        if not isfinite(squared_deviation) or not isfinite(squared_deviation_sum):
            raise ValueError("index_closes_invalid")

    scaled_volatility = sqrt(squared_deviation_sum / len(scaled_returns))
    volatility = scaled_volatility * scale
    annualized_volatility = volatility * sqrt(TRADING_DAYS_PER_YEAR)
    if not all(isfinite(value) for value in (scaled_volatility, volatility, annualized_volatility)):
        raise ValueError("index_closes_invalid")
    return annualized_volatility
