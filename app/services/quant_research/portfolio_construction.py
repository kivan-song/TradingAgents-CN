"""周频防守型策略的确定性目标组合构建器。"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class PortfolioConstraints:
    """目标组合的持仓、换仓与权重上限。"""

    max_positions: int = 10
    entry_rank: int = 10
    hold_rank: int = 15
    max_replacements: int = 3
    max_stock_weight: float = 0.12
    max_industry_weight: float = 0.30

    def __post_init__(self) -> None:
        if self.max_positions <= 0:
            raise ValueError("max_positions 必须为正数")
        if self.entry_rank <= 0 or self.hold_rank < self.entry_rank:
            raise ValueError("排名阈值必须为正数且 hold_rank 不小于 entry_rank")
        if self.max_replacements < 0:
            raise ValueError("max_replacements 不能为负数")
        if not 0 < self.max_stock_weight <= 1:
            raise ValueError("max_stock_weight 必须在 (0, 1] 内")
        if not 0 < self.max_industry_weight <= 1:
            raise ValueError("max_industry_weight 必须在 (0, 1] 内")


def build_target_weights(
    ranked: Iterable[Mapping[str, Any]],
    current_codes: Iterable[str],
    constraints: PortfolioConstraints | None = None,
) -> dict[str, float]:
    """按排名缓冲与风险约束，生成允许持有现金的目标权重。"""

    rules = constraints or PortfolioConstraints()
    securities = _valid_securities(ranked)
    current = {str(code).strip() for code in current_codes if str(code).strip()}

    current_securities = [
        security for code, security in securities.items() if code in current
    ]
    retained_candidates = [
        security
        for security in current_securities
        if security["rank"] <= rules.hold_rank
    ]
    over_position_limit = max(0, len(current_securities) - rules.max_positions)
    ordinary_exit_candidates = {
        security["code"]
        for security in current_securities
        if security["rank"] > rules.hold_rank
    }
    ordinary_exit_candidates.update(
        security["code"]
        for security in list(reversed(_ordered(current_securities)))[:over_position_limit]
    )
    normal_drop_pool = [
        security
        for security in reversed(_ordered(current_securities))
        if security["code"] in ordinary_exit_candidates
    ]
    normal_dropped = {
        security["code"] for security in normal_drop_pool[: rules.max_replacements]
    }
    retained = [
        security for security in retained_candidates if security["code"] not in normal_dropped
    ]
    retained = _ordered(retained)
    permitted_entries = max(0, rules.max_positions - len(retained))
    if current:
        permitted_entries = min(permitted_entries, rules.max_replacements)

    candidates = [
        security
        for code, security in securities.items()
        if code not in current and security["rank"] <= rules.entry_rank
    ]
    selected = retained + _ordered(candidates)[: max(0, permitted_entries)]
    selected = _ordered(selected)[: max(rules.max_positions, len(retained))]
    return _constrained_inverse_volatility_weights(selected, rules)


def _valid_securities(ranked: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    valid: dict[str, dict[str, Any]] = {}
    for item in ranked:
        code = str(item.get("code") or "").strip()
        rank = _positive_finite(item.get("rank"))
        volatility = _positive_finite(item.get("volatility_60d"))
        if not code or rank is None or volatility is None or not _is_available(item):
            continue
        security = dict(item)
        security.update(
            code=code,
            rank=int(rank) if rank.is_integer() else rank,
            volatility_60d=volatility,
            industry=_industry_name(item.get("industry")),
        )
        previous = valid.get(code)
        if previous is None or _ordering_key(security) < _ordering_key(previous):
            valid[code] = security
    return valid


def _is_available(security: Mapping[str, Any]) -> bool:
    return bool(security.get("eligible", True)) and bool(security.get("tradable", True))


def _positive_finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _industry_name(value: Any) -> str:
    name = str(value or "").strip()
    return name or "未知"


def _ordered(securities: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(securities, key=_ordering_key)


def _ordering_key(security: Mapping[str, Any]) -> tuple[float, str]:
    return float(security["rank"]), str(security["code"])


def _constrained_inverse_volatility_weights(
    selected: Iterable[Mapping[str, Any]], rules: PortfolioConstraints
) -> dict[str, float]:
    securities = list(_ordered(selected))
    weights = {str(security["code"]): 0.0 for security in securities}
    inverse_volatility = {
        str(security["code"]): 1.0 / float(security["volatility_60d"])
        for security in securities
    }
    industries = {
        str(security["code"]): str(security["industry"]) for security in securities
    }
    industry_weights = {industry: 0.0 for industry in industries.values()}
    remaining = 1.0
    epsilon = 1e-12

    while remaining > epsilon:
        active = [
            code
            for code in weights
            if weights[code] < rules.max_stock_weight - epsilon
            and industry_weights[industries[code]] < rules.max_industry_weight - epsilon
        ]
        if not active:
            break
        inverse_total = sum(inverse_volatility[code] for code in active)
        scale = remaining / inverse_total
        for code in active:
            stock_capacity = rules.max_stock_weight - weights[code]
            industry = industries[code]
            industry_inverse_total = sum(
                inverse_volatility[member]
                for member in active
                if industries[member] == industry
            )
            industry_capacity = (
                rules.max_industry_weight - industry_weights[industry]
            ) / industry_inverse_total
            scale = min(scale, stock_capacity / inverse_volatility[code], industry_capacity)
        if scale <= epsilon:
            break
        allocated = 0.0
        for code in active:
            addition = scale * inverse_volatility[code]
            weights[code] += addition
            industry_weights[industries[code]] += addition
            allocated += addition
        remaining -= allocated

    return {code: weight for code, weight in weights.items() if weight > epsilon}
