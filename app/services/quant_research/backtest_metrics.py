from __future__ import annotations

from math import isfinite, sqrt
from statistics import pstdev
from typing import Any


TRADING_DAYS_PER_YEAR = 252


def build_backtest_metrics(
    initial_cash: float,
    equity_curve: list[dict],
    fills: list[dict],
    benchmark_curve: list[dict] | None = None,
    risk_free_rate: float = 0.0,
    risk_decisions: list[dict] | None = None,
    blocked_risk_exits: list[dict] | None = None,
    rejections: list[dict] | None = None,
) -> dict:
    """从回测账本输出构建不依赖服务状态的收益、风险与成本诊断指标。"""
    initial_equity = _positive_finite(initial_cash)
    if initial_equity is None:
        return _empty_metrics()

    curve_points = _valid_curve_points(equity_curve)
    equities = [initial_equity, *[point["equity"] for point in curve_points]]
    final_equity = equities[-1]
    trading_day_count = len(curve_points)
    daily_returns = [
        current / previous - 1
        for previous, current in zip(equities, equities[1:])
        if previous > 0
    ]
    cumulative_return = _safe_return(final_equity, initial_equity)
    annualized_return = _annualized_return(
        cumulative_return, final_equity, trading_day_count
    )
    max_drawdown, max_drawdown_duration = _drawdown_metrics(equities)
    annualized_volatility = _annualized_volatility(daily_returns)
    daily_risk_free_rate = _daily_risk_free_rate(risk_free_rate)
    sharpe_ratio = _sharpe_ratio(daily_returns, daily_risk_free_rate)
    sortino_ratio = _sortino_ratio(daily_returns, daily_risk_free_rate)
    calmar_ratio = _safe_ratio(annualized_return, abs(max_drawdown))

    transaction_cost = sum(
        _finite_float(fill.get("cost"), default=0.0) for fill in fills
    )
    total_notional = sum(_fill_notional(fill) for fill in fills)
    turnover = _safe_ratio(total_notional, initial_equity)
    annualized_turnover = (
        turnover * TRADING_DAYS_PER_YEAR / trading_day_count
        if trading_day_count > 0
        else 0.0
    )
    gross_return = _safe_return(final_equity + transaction_cost, initial_equity)
    monthly_returns = _period_returns(curve_points, "month", initial_equity)
    yearly_returns = _period_returns(curve_points, "year", initial_equity)
    metrics = {
        "cumulative_return": _rounded(cumulative_return),
        "net_return": _rounded(cumulative_return),
        "gross_return": _rounded(gross_return),
        "annualized_return": _rounded(annualized_return),
        "max_drawdown": _rounded(max_drawdown),
        "max_drawdown_duration": max_drawdown_duration,
        "annualized_volatility": _rounded(annualized_volatility),
        "sharpe_ratio": _rounded(sharpe_ratio),
        "sortino_ratio": _rounded(sortino_ratio),
        "calmar_ratio": _rounded(calmar_ratio),
        "monthly_returns": monthly_returns,
        "yearly_returns": yearly_returns,
        "monthly_win_rate": _rounded(
            _safe_ratio(
                sum(item["return"] > 0 for item in monthly_returns),
                len(monthly_returns),
            )
        ),
        "worst_five_months": sorted(monthly_returns, key=lambda item: item["return"])[
            :5
        ],
        "turnover": _rounded(turnover),
        "two_sided_turnover": _rounded(turnover),
        "annualized_turnover": _rounded(annualized_turnover),
        "transaction_cost": _rounded(transaction_cost, digits=2),
        "cost_to_gross_profit": _rounded(
            _safe_ratio(transaction_cost, max(0.0, initial_equity * gross_return))
        ),
        "fill_count": len(fills),
    }
    if benchmark_curve is not None:
        metrics.update(_benchmark_metrics(benchmark_curve, initial_equity, trading_day_count))
    if any(
        value is not None
        for value in (risk_decisions, blocked_risk_exits, rejections)
    ):
        metrics.update(
            _risk_metrics(
                curve_points,
                risk_decisions or [],
                blocked_risk_exits or [],
                rejections or [],
            )
        )
    return metrics


def _empty_metrics() -> dict:
    return {
        "cumulative_return": 0.0,
        "net_return": 0.0,
        "gross_return": 0.0,
        "annualized_return": 0.0,
        "max_drawdown": 0.0,
        "max_drawdown_duration": 0,
        "annualized_volatility": 0.0,
        "sharpe_ratio": 0.0,
        "sortino_ratio": 0.0,
        "calmar_ratio": 0.0,
        "monthly_returns": [],
        "yearly_returns": [],
        "monthly_win_rate": 0.0,
        "worst_five_months": [],
        "turnover": 0.0,
        "two_sided_turnover": 0.0,
        "annualized_turnover": 0.0,
        "transaction_cost": 0.0,
        "cost_to_gross_profit": 0.0,
        "fill_count": 0,
    }


def _valid_curve_points(equity_curve: list[dict]) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for index, point in enumerate(equity_curve):
        equity = _finite_float(point.get("equity"), default=None)
        if equity is None:
            continue
        trade_date = point.get("trade_date")
        date_key = getattr(trade_date, "isoformat", lambda: str(trade_date))()
        points.append(
            {
                "equity": equity,
                "month": date_key[:7],
                "year": date_key[:4],
                "index": index,
                "cash": _finite_float(point.get("cash"), default=0.0) or 0.0,
                "position_value": _finite_float(point.get("position_value"), default=0.0) or 0.0,
                "exposure": _finite_float(point.get("exposure"), default=0.0) or 0.0,
            }
        )
    return points


def _period_returns(
    curve_points: list[dict[str, Any]], period: str, initial_equity: float
) -> list[dict]:
    last_equity_by_period: dict[str, float] = {}
    for point in curve_points:
        last_equity_by_period[point[period]] = point["equity"]

    previous_equity = initial_equity
    key_name = "month" if period == "month" else "year"
    returns: list[dict] = []
    for period_key, ending_equity in last_equity_by_period.items():
        returns.append(
            {
                key_name: period_key,
                "return": _rounded(_safe_return(ending_equity, previous_equity)),
            }
        )
        previous_equity = ending_equity
    return returns


def _drawdown_metrics(equities: list[float]) -> tuple[float, int]:
    peak = equities[0]
    max_drawdown = 0.0
    current_duration = 0
    max_duration = 0
    for equity in equities:
        if equity >= peak:
            peak = equity
            current_duration = 0
            continue
        current_duration += 1
        max_duration = max(max_duration, current_duration)
        max_drawdown = min(max_drawdown, _safe_return(equity, peak))
    return max_drawdown, max_duration


def _annualized_return(
    cumulative_return: float, final_equity: float, trading_day_count: int
) -> float:
    if trading_day_count <= 0 or final_equity <= 0 or cumulative_return <= -1:
        return 0.0
    try:
        return _finite_float(
            (1 + cumulative_return) ** (TRADING_DAYS_PER_YEAR / trading_day_count) - 1,
            default=0.0,
        )
    except OverflowError:
        return 0.0


def _annualized_volatility(daily_returns: list[float]) -> float:
    if len(daily_returns) <= 1:
        return 0.0
    return _finite_float(pstdev(daily_returns) * sqrt(TRADING_DAYS_PER_YEAR), default=0.0)


def _sharpe_ratio(daily_returns: list[float], daily_risk_free_rate: float) -> float:
    if len(daily_returns) <= 1:
        return 0.0
    excess_returns = [item - daily_risk_free_rate for item in daily_returns]
    volatility = pstdev(excess_returns)
    return _safe_ratio(sum(excess_returns) / len(excess_returns), volatility) * sqrt(
        TRADING_DAYS_PER_YEAR
    )


def _sortino_ratio(daily_returns: list[float], daily_risk_free_rate: float) -> float:
    if not daily_returns:
        return 0.0
    excess_returns = [item - daily_risk_free_rate for item in daily_returns]
    downside_deviation = sqrt(
        sum(min(0.0, item) ** 2 for item in excess_returns) / len(excess_returns)
    )
    return _safe_ratio(sum(excess_returns) / len(excess_returns), downside_deviation) * sqrt(
        TRADING_DAYS_PER_YEAR
    )


def _benchmark_metrics(
    benchmark_curve: list[dict], initial_equity: float, trading_day_count: int
) -> dict:
    points = _valid_curve_points(benchmark_curve)
    if not points:
        return {"benchmark_cumulative_return": 0.0, "benchmark_annualized_return": 0.0}
    benchmark_return = _safe_return(points[-1]["equity"], initial_equity)
    return {
        "benchmark_cumulative_return": _rounded(benchmark_return),
        "benchmark_annualized_return": _rounded(
            _annualized_return(benchmark_return, points[-1]["equity"], trading_day_count)
        ),
    }


def _daily_risk_free_rate(risk_free_rate: float) -> float:
    annual_rate = _finite_float(risk_free_rate, default=0.0)
    if annual_rate <= -1:
        return 0.0
    return _finite_float((1 + annual_rate) ** (1 / TRADING_DAYS_PER_YEAR) - 1, default=0.0)


def _fill_notional(fill: dict) -> float:
    quantity = _finite_float(fill.get("quantity"), default=0.0)
    price = _finite_float(fill.get("price"), default=0.0)
    return abs(quantity * price) if isfinite(quantity * price) else 0.0


def _safe_return(current: float, previous: float) -> float:
    return _safe_ratio(current, previous) - 1 if previous > 0 else 0.0


def _safe_ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return _finite_float(numerator / denominator, default=0.0)


def _positive_finite(value: float) -> float | None:
    converted = _finite_float(value, default=None)
    return converted if converted is not None and converted > 0 else None


def _finite_float(value: Any, default: float | None = 0.0) -> float | None:
    try:
        converted = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return converted if isfinite(converted) else default


def _rounded(value: float, digits: int = 8) -> float:
    return round(_finite_float(value, default=0.0) or 0.0, digits)


def _risk_metrics(
    curve_points: list[dict[str, Any]],
    risk_decisions: list[dict],
    blocked_risk_exits: list[dict],
    rejections: list[dict],
) -> dict:
    stock_ratios: list[float] = []
    cash_ratios: list[float] = []
    for point in curve_points:
        equity = _finite_float(point.get("equity"), default=0.0) or 0.0
        if equity <= 0:
            continue
        stock_ratios.append(_safe_ratio(_finite_float(point.get("position_value"), default=0.0) or 0.0, equity))
        cash_ratios.append(_safe_ratio(_finite_float(point.get("cash"), default=0.0) or 0.0, equity))
    exposure_days = {"0.0": 0, "0.3": 0, "0.6": 0, "1.0": 0}
    for decision in risk_decisions:
        exposure = _finite_float(decision.get("exposure"), default=None)
        key = f"{exposure:.1f}" if exposure in {0.0, 0.3, 0.6, 1.0} else None
        if key is not None:
            exposure_days[key] += 1
    return {
        "average_stock_exposure": _rounded(_safe_ratio(sum(stock_ratios), len(stock_ratios))),
        "average_cash_ratio": _rounded(_safe_ratio(sum(cash_ratios), len(cash_ratios))),
        "exposure_days": exposure_days,
        "blocked_risk_exit_count": len(blocked_risk_exits),
        "blocked_risk_exit_reasons": _reason_counts(blocked_risk_exits),
        "rejection_reasons": _reason_counts(rejections),
    }


def _reason_counts(items: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        reason = str(item.get("reason") or "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    return dict(sorted(counts.items()))
