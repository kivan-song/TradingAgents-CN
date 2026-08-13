"""回测实验的可比性校验与指标比较。"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.services.quant_research.experiment_service import ExperimentService


class ExperimentComparisonService:
    """读取已完成回测并输出稳定的实验比较视图。"""

    collection_name = "quant_research_backtests"
    experiment_order = (
        "baseline",
        "market_regime",
        "drawdown_guard",
        "target_volatility",
        "combined_risk",
        "stability_matrix",
    )
    experiment_aliases = {
        "baseline": "baseline",
        "market": "market_regime",
        "market_regime": "market_regime",
        "drawdown": "drawdown_guard",
        "drawdown_guard": "drawdown_guard",
        "volatility": "target_volatility",
        "target_volatility": "target_volatility",
        "combined": "combined_risk",
        "combined_risk": "combined_risk",
        "stability": "stability_matrix",
        "stability_matrix": "stability_matrix",
    }
    target = {"annualized_return": 0.10, "max_drawdown": -0.05}
    stability_matrix = {
        "position_counts": [8, 10],
        "drawdown_threshold_offsets": [-0.005, 0.005],
        "target_volatilities": [0.07, 0.08, 0.09],
    }

    def __init__(self, database: Any):
        self.database = database
        self.backtests = database[self.collection_name]

    async def compare(self, backtest_ids: list[str]) -> dict:
        if len(backtest_ids) < 2:
            raise ValueError("at_least_two_backtests_required")
        documents = await self.backtests.find(
            {"backtest_id": {"$in": backtest_ids}}, {"_id": 0}
        ).to_list(None)
        if len(documents) != len(set(backtest_ids)):
            raise KeyError("backtest_not_found")

        common_definition, reasons = self._common_definition(documents)
        ordered_documents = sorted(documents, key=self._sort_key)
        return {
            "comparable": not reasons,
            "common_definition": common_definition,
            "incomparable_reasons": reasons,
            "target": dict(self.target),
            "rows": [self._metric_row(document) for document in ordered_documents],
            "stability_matrix": {
                **self.stability_matrix,
                "main_parameters": self._main_parameters(ordered_documents),
            },
        }

    def _common_definition(self, documents: list[dict]) -> tuple[dict, list[str]]:
        first = documents[0]
        reference = self._definition_values(first)
        reasons: list[str] = []
        experiment_service = ExperimentService()
        for document in documents[1:]:
            try:
                experiment_service.assert_comparable(first, document)
            except ValueError as error:
                self._append_reason(reasons, str(error))
            values = self._definition_values(document)
            for field in (
                "cost_rules",
                "market_data_version",
                "benchmark_version",
                "benchmark_index",
                "risk_free_rate",
            ):
                if values[field] != reference[field]:
                    self._append_reason(reasons, f"experiments_not_comparable:{field}")

        return {
            "history_range": {
                "start_date": reference["start_date"],
                "end_date": reference["end_date"],
            },
            "data_version": reference["data_version"],
            "market_data_version": reference["market_data_version"] if not any(
                reason.endswith(":market_data_version") for reason in reasons
            ) else None,
            "cost_rules": reference["cost_rules"],
            "corporate_action_mode": reference["corporate_action_mode"],
            "execution_rules_version": reference["execution_rules_version"],
            "benchmark_index": reference["benchmark_index"],
            "benchmark_version": reference["benchmark_version"] if not any(
                reason.endswith(":benchmark_version") for reason in reasons
            ) else None,
            "risk_free_rate": reference["risk_free_rate"],
        }, reasons

    @staticmethod
    def _append_reason(reasons: list[str], reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    @staticmethod
    def _definition_values(document: dict) -> dict:
        definition = document.get("definition", document)
        benchmark_version = document.get("benchmark_version") or definition.get(
            "benchmark_version"
        )
        return {
            "start_date": definition.get("start_date"),
            "end_date": definition.get("end_date"),
            "data_version": definition.get("data_version", document.get("data_version")),
            "cost_rules": document.get(
                "cost_rules",
                definition.get(
                    "cost_rules",
                    {"rate": 0.0003, "min": 5.0, "stamp_duty_rate": 0.0005},
                ),
            ),
            "corporate_action_mode": definition.get(
                "corporate_action_mode", document.get("corporate_action_mode")
            ),
            "execution_rules_version": definition.get(
                "execution_rules_version", document.get("execution_rules_version")
            ),
            "market_data_version": document.get("market_data_version"),
            "benchmark_index": (
                benchmark_version.get("index_code")
                if isinstance(benchmark_version, dict)
                else definition.get("benchmark_index", "000300.SH")
            ),
            "benchmark_version": benchmark_version,
            "risk_free_rate": definition.get("risk_free_rate", 0.0),
        }

    def _sort_key(self, document: dict) -> tuple[int, str]:
        group = self._experiment_group(document)
        try:
            return self.experiment_order.index(group), str(document["backtest_id"])
        except ValueError:
            return len(self.experiment_order), str(document["backtest_id"])

    def _metric_row(self, document: dict) -> dict:
        metrics = document.get("metrics") or {}
        annualized_return = metrics.get("annualized_return")
        max_drawdown = metrics.get("max_drawdown")
        return {
            "backtest_id": document["backtest_id"],
            "experiment_group": self._experiment_group(document),
            "annualized_return": annualized_return,
            "max_drawdown": max_drawdown,
            "sharpe_ratio": metrics.get("sharpe_ratio"),
            "calmar_ratio": metrics.get("calmar_ratio"),
            "turnover": metrics.get("turnover"),
            "transaction_cost": metrics.get("transaction_cost"),
            "average_exposure": self._average_exposure(document.get("exposure_curve", [])),
            "meets_both_targets": (
                isinstance(annualized_return, (int, float))
                and isinstance(max_drawdown, (int, float))
                and annualized_return >= self.target["annualized_return"]
                and max_drawdown >= self.target["max_drawdown"]
            ),
        }

    @staticmethod
    def _average_exposure(exposure_curve: Iterable[dict]) -> float | None:
        exposures = [
            float(item["exposure"])
            for item in exposure_curve
            if isinstance(item.get("exposure"), (int, float))
        ]
        return round(sum(exposures) / len(exposures), 6) if exposures else None

    def _experiment_group(self, document: dict) -> str | None:
        definition = document.get("definition", document)
        raw_group = (
            definition.get("experiment_group")
            or definition.get("experiment_type")
            or definition.get("variant")
        )
        return self.experiment_aliases.get(raw_group, raw_group)

    def _main_parameters(self, documents: list[dict]) -> dict:
        document = next(
            (
                item
                for item in documents
                if self._experiment_group(item) == "baseline"
            ),
            documents[0],
        )
        definition = document.get("definition", document)
        risk_config = definition.get("risk_config") or {}
        return {
            "top_n": definition.get("top_n"),
            "target_volatility": risk_config.get("target_volatility", 0.08),
        }
