from statistics import mean
from typing import Any, Iterable


class FactorService:
    def score(self, securities: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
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

    @staticmethod
    def _add_percentile_score(
        securities: list[dict[str, Any]], field: str, descending: bool
    ) -> None:
        ordered = sorted(securities, key=lambda security: security[field], reverse=descending)
        denominator = max(1, len(ordered) - 1)
        for index, security in enumerate(ordered):
            security[f"{field}_score"] = 100 * (len(ordered) - 1 - index) / denominator
