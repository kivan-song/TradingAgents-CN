from math import ceil, isfinite
from statistics import mean
from typing import Any, Iterable


class FactorService:
    def score(
        self,
        securities: Iterable[dict[str, Any]],
        strategy_id: str = "a_share_quality_value_momentum_v1",
    ) -> list[dict[str, Any]]:
        if strategy_id == "a_share_equal_weight_v1":
            return [
                {**security, "composite_score": 0.0}
                for security in sorted(securities, key=lambda security: security["code"])
            ]
        if strategy_id == "a_share_quality_value_robust_trend_v2":
            return self._score_robust_trend(securities)
        if strategy_id == "a_share_defensive_multifactor_v3":
            return self._score_robust_trend(
                securities,
                factor_weights={
                    "quality_score": 0.30,
                    "robust_trend_score": 0.30,
                    "low_volatility_score": 0.25,
                    "value_score": 0.15,
                },
                include_rank=True,
                defensive=True,
            )
        if strategy_id != "a_share_quality_value_momentum_v1":
            raise ValueError(f"unsupported_strategy:{strategy_id}")
        scored = [
            dict(security)
            for security in securities
            if security.get("pe", 0) > 0 and security.get("pb", 0) > 0
        ]
        if not scored:
            return []

        for field, descending in (
            ("roe", True),
            ("operating_cashflow_to_net_income", True),
            ("pe", False),
            ("pb", False),
            ("return_20d", True),
            ("return_60d", True),
        ):
            self._add_percentile_score(scored, field, descending)

        for security in scored:
            security["quality_score"] = mean(
                (security["roe_score"], security["operating_cashflow_to_net_income_score"])
            )
            security["value_score"] = mean((security["pe_score"], security["pb_score"]))
            security["momentum_score"] = mean(
                (security["return_20d_score"], security["return_60d_score"])
            )
            security["composite_score"] = mean(
                (security["quality_score"], security["value_score"], security["momentum_score"])
            )

        return sorted(scored, key=lambda security: security["composite_score"], reverse=True)

    def _score_robust_trend(
        self,
        securities: Iterable[dict[str, Any]],
        factor_weights: dict[str, float] | None = None,
        include_rank: bool = False,
        defensive: bool = False,
    ) -> list[dict[str, Any]]:
        required = ("roe", "operating_cashflow_to_net_income", "pe", "pb", "robust_trend_return", "volatility_60d", "return_10d", "ma20_deviation")
        scored = [
            dict(security)
            for security in securities
            if all(security.get(field) is not None for field in required)
            and security.get("pe", 0) > 0
            and security.get("pb", 0) > 0
            and (
                not defensive
                or (
                    all(isfinite(security[field]) for field in required)
                    and security["volatility_60d"] > 0
                )
            )
        ]
        if not scored:
            return []
        heat_count = max(1, ceil(len(scored) * 0.05))
        if defensive:
            heat_ranks: dict[str, list[int]] = {item["code"]: [] for item in scored}
            for field in ("return_10d", "ma20_deviation"):
                for index, item in enumerate(
                    sorted(scored, key=lambda item: (-item[field], item["code"])),
                    start=1,
                ):
                    heat_ranks[item["code"]].append(index)
            hot_codes = {
                item["code"]
                for item in sorted(
                    scored,
                    key=lambda item: (mean(heat_ranks[item["code"]]), item["code"]),
                )[:heat_count]
            }
        else:
            hot_codes = set()
            for field in ("return_10d", "ma20_deviation"):
                hot_codes.update(item["code"] for item in sorted(scored, key=lambda item: item[field], reverse=True)[:heat_count])
        scored = [{**security, "short_term_heat_excluded": False} for security in scored if security["code"] not in hot_codes]
        if not scored:
            return []
        for field, descending in (("roe", True), ("operating_cashflow_to_net_income", True), ("pe", False), ("pb", False), ("robust_trend_return", True), ("volatility_60d", False)):
            self._add_percentile_score(scored, field, descending)
        for security in scored:
            security["quality_score"] = mean((security["roe_score"], security["operating_cashflow_to_net_income_score"]))
            security["value_score"] = mean((security["pe_score"], security["pb_score"]))
            security["robust_trend_score"] = security["robust_trend_return_score"]
            security["low_volatility_score"] = security["volatility_60d_score"]
            if factor_weights is None:
                security["composite_score"] = security["quality_score"] * 0.35 + security["value_score"] * 0.30 + security["robust_trend_score"] * 0.20 + security["low_volatility_score"] * 0.15
            else:
                security["composite_score"] = sum(
                    security[field] * weight
                    for field, weight in factor_weights.items()
                )
        ranked = sorted(scored, key=lambda security: security["composite_score"], reverse=True)
        if include_rank:
            for rank, security in enumerate(ranked, start=1):
                security["rank"] = rank
        return ranked

    @staticmethod
    def _add_percentile_score(
        securities: list[dict[str, Any]], field: str, descending: bool
    ) -> None:
        ordered = sorted(securities, key=lambda security: security[field], reverse=descending)
        denominator = max(1, len(ordered) - 1)
        for index, security in enumerate(ordered):
            security[f"{field}_score"] = 100 * (len(ordered) - 1 - index) / denominator
