from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from math import floor, isfinite, sqrt
from numbers import Real


TRADING_DAYS_PER_YEAR = 252
WARMUP_SAMPLES = 120


@dataclass(frozen=True)
class RiskDecision:
    """无外部状态依赖的市场风险仓位决策。"""

    exposure: float
    reason: str
    diagnostics: dict[str, object] | None = None


class DrawdownGuard:
    """基于组合净值的确定性回撤保护状态机。"""

    def __init__(self) -> None:
        self.historical_peak: float | None = None
        self.current_exposure = 1.0
        self.observation_remaining = 0
        self.recovery_count = 0
        self.recent_low_date: date | None = None
        self._recent_low_equity: float | None = None
        self._last_trade_date: date | None = None

    def update(
        self,
        trade_date: date,
        equity: float,
        market_exposure: float,
        blocked_sell: bool = False,
    ) -> RiskDecision:
        """更新收盘后风险状态，并返回下一交易日的最大组合仓位。"""
        normalized_date, normalized_equity, normalized_market = _validated_drawdown_input(
            trade_date,
            equity,
            market_exposure,
            blocked_sell,
        )
        if self._last_trade_date is not None and normalized_date <= self._last_trade_date:
            raise ValueError("drawdown_input_invalid")
        self._last_trade_date = normalized_date

        if self.historical_peak is None:
            self.historical_peak = normalized_equity
            self._recent_low_equity = normalized_equity
            self.recent_low_date = normalized_date
            return self._decision("drawdown_clear", normalized_market, 0.0, blocked_sell)

        if normalized_equity > self.historical_peak:
            self.historical_peak = normalized_equity
            self._recent_low_equity = normalized_equity
            self.recent_low_date = normalized_date

        drawdown = normalized_equity / self.historical_peak - 1.0
        if not isfinite(drawdown):
            raise ValueError("drawdown_input_invalid")

        is_new_low = self._recent_low_equity is None or normalized_equity < self._recent_low_equity
        if is_new_low:
            self._recent_low_equity = normalized_equity
            self.recent_low_date = normalized_date
            self.recovery_count = 0

        drawdown_cap = _drawdown_exposure_cap(drawdown)
        if self.current_exposure > drawdown_cap:
            self.current_exposure = drawdown_cap
            self.recovery_count = 0
            if drawdown_cap == 0.0:
                self.observation_remaining = 5
                return self._decision("drawdown_stop", normalized_market, drawdown, blocked_sell)
            return self._decision("drawdown_limit", normalized_market, drawdown, blocked_sell)

        if self.current_exposure == 0.0 and self.observation_remaining > 0:
            if is_new_low:
                self.observation_remaining = 5
            else:
                self.observation_remaining -= 1
            return self._decision("drawdown_observation", normalized_market, drawdown, blocked_sell)

        if self.current_exposure >= drawdown_cap:
            return self._decision("drawdown_limit", normalized_market, drawdown, blocked_sell)

        if blocked_sell:
            self.recovery_count = 0
            return self._decision("drawdown_recovery_blocked_sell", normalized_market, drawdown, True)

        if is_new_low:
            return self._decision("drawdown_recovery_wait", normalized_market, drawdown, blocked_sell)

        self.recovery_count += 1
        if self.recovery_count < 3:
            return self._decision("drawdown_recovery_wait", normalized_market, drawdown, blocked_sell)

        self.current_exposure = _next_recovery_tier(self.current_exposure)
        self.recovery_count = 0
        return self._decision("drawdown_recovery", normalized_market, drawdown, blocked_sell)

    def _decision(
        self,
        reason: str,
        market_exposure: float,
        drawdown: float,
        blocked_sell: bool,
    ) -> RiskDecision:
        exposure = min(self.current_exposure, market_exposure)
        diagnostics = {
            "historical_peak": self.historical_peak,
            "drawdown": drawdown,
            "guard_exposure": self.current_exposure,
            "market_exposure": market_exposure,
            "observation_remaining": self.observation_remaining,
            "recovery_count": self.recovery_count,
            "recent_low_date": self.recent_low_date,
            "blocked_sell": blocked_sell,
        }
        return RiskDecision(exposure, reason, diagnostics)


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


def volatility_exposure(
    returns: list[float],
    target: float = 0.08,
    window: int = 20,
    min_samples: int = 15,
) -> RiskDecision:
    """按目标年化波动率向下离散化仓位，且始终不加杠杆。"""
    normalized_target, normalized_window, normalized_min_samples = _validated_volatility_config(
        target,
        window,
        min_samples,
    )
    normalized_returns = _validated_returns(returns)
    sample = normalized_returns[-normalized_window:]
    if len(sample) < normalized_min_samples:
        return RiskDecision(
            0.6,
            "volatility_warmup",
            {"sample_size": len(sample), "min_samples": normalized_min_samples},
        )

    annualized_volatility = _annualized_volatility_from_returns(sample)
    raw_exposure = 1.0 if annualized_volatility == 0.0 else min(1.0, normalized_target / annualized_volatility)
    if not isfinite(raw_exposure):
        raise ValueError("returns_invalid")
    exposure = max(0.0, min(1.0, floor(raw_exposure * 10 + 1e-12) / 10))
    return RiskDecision(
        exposure,
        "volatility_target",
        {
            "sample_size": len(sample),
            "annualized_volatility": annualized_volatility,
            "raw_exposure": raw_exposure,
        },
    )


def combine_exposures(*decisions: RiskDecision) -> RiskDecision:
    """合并独立风控结果：采用最小仓位并保留全部诊断信息。"""
    if not decisions:
        raise ValueError("risk_decisions_invalid")

    components: list[dict[str, object]] = []
    for decision in decisions:
        if not isinstance(decision, RiskDecision) or not _is_valid_exposure(decision.exposure):
            raise ValueError("risk_decisions_invalid")
        components.append(
            {
                "reason": decision.reason,
                "exposure": decision.exposure,
                "diagnostics": decision.diagnostics,
            }
        )
    return RiskDecision(
        min(decision.exposure for decision in decisions),
        "|".join(decision.reason for decision in decisions),
        {"components": components},
    )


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


def _validated_drawdown_input(
    trade_date: date,
    equity: float,
    market_exposure: float,
    blocked_sell: bool,
) -> tuple[date, float, float]:
    if not isinstance(trade_date, date) or isinstance(trade_date, datetime) or not isinstance(blocked_sell, bool):
        raise ValueError("drawdown_input_invalid")
    if not _is_valid_positive_number(equity) or not _is_valid_exposure(market_exposure):
        raise ValueError("drawdown_input_invalid")
    return trade_date, float(equity), float(market_exposure)


def _drawdown_exposure_cap(drawdown: float) -> float:
    if drawdown <= -0.045:
        return 0.0
    if drawdown <= -0.035:
        return 0.3
    if drawdown <= -0.025:
        return 0.6
    return 1.0


def _next_recovery_tier(exposure: float) -> float:
    if exposure < 0.3:
        return 0.3
    if exposure < 0.6:
        return 0.6
    return 1.0


def _validated_volatility_config(target: float, window: int, min_samples: int) -> tuple[float, int, int]:
    if not _is_valid_positive_number(target):
        raise ValueError("volatility_config_invalid")
    if (
        isinstance(window, bool)
        or isinstance(min_samples, bool)
        or not isinstance(window, int)
        or not isinstance(min_samples, int)
        or window <= 0
        or min_samples <= 0
        or min_samples > window
    ):
        raise ValueError("volatility_config_invalid")
    return float(target), window, min_samples


def _validated_returns(returns: list[float]) -> list[float]:
    if not isinstance(returns, list):
        raise ValueError("returns_invalid")
    normalized_returns: list[float] = []
    for value in returns:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError("returns_invalid")
        try:
            normalized = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("returns_invalid") from exc
        if not isfinite(normalized):
            raise ValueError("returns_invalid")
        normalized_returns.append(normalized)
    return normalized_returns


def _is_valid_positive_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    try:
        normalized = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return isfinite(normalized) and normalized > 0.0


def _is_valid_exposure(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    try:
        normalized = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return isfinite(normalized) and 0.0 <= normalized <= 1.0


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


def _annualized_volatility_from_returns(returns: list[float]) -> float:
    scale = max((abs(value) for value in returns), default=0.0)
    if not isfinite(scale):
        raise ValueError("returns_invalid")
    if scale == 0.0:
        return 0.0

    scaled_returns = [value / scale for value in returns]
    mean = sum(scaled_returns) / len(scaled_returns)
    squared_deviation_sum = sum((value - mean) ** 2 for value in scaled_returns)
    scaled_volatility = sqrt(squared_deviation_sum / len(scaled_returns))
    annualized_volatility = scaled_volatility * scale * sqrt(TRADING_DAYS_PER_YEAR)
    if not isfinite(annualized_volatility):
        raise ValueError("returns_invalid")
    return annualized_volatility
