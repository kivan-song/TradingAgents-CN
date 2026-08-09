from datetime import date
from typing import Any, Iterable

from app.services.quant_research.data_snapshot_service import DataSnapshotService
from app.services.quant_research.factor_service import FactorService
from app.services.quant_research.universe_service import UniverseService


class ResearchService:
    @staticmethod
    def get_default_strategy() -> dict:
        return {
            "id": "a_share_quality_value_momentum_v1",
            "name": "A股质量-估值-动量多因子",
            "top_n": 30,
            "initial_cash": 100_000,
            "frequencies": ["weekly", "monthly"],
            "factors": {
                "quality": ["roe", "operating_cashflow_to_net_income"],
                "value": ["pe", "pb"],
                "momentum": ["return_20d", "return_60d"],
            },
        }

    async def preview_candidates(self, signal_date: date) -> dict:
        securities, snapshot_exclusions = await DataSnapshotService().load_snapshot(
            signal_date
        )
        universe, universe_exclusions = UniverseService.build(securities, signal_date)
        candidates = self.score_snapshot(universe)[: self.get_default_strategy()["top_n"]]
        return {
            "signal_date": signal_date.isoformat(),
            "statistics": {
                "snapshot_eligible": len(securities),
                "universe_eligible": len(universe),
                "ranked_candidates": len(candidates),
                "snapshot_exclusions": snapshot_exclusions,
                "universe_exclusions": universe_exclusions,
            },
            "candidates": candidates,
        }

    @staticmethod
    def score_snapshot(securities: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Score the complete eligible universe for a point-in-time snapshot."""
        ranked = FactorService().score(securities)
        return [
            {**security, "rank": rank, "universe_mode": "transitional"}
            for rank, security in enumerate(ranked, start=1)
        ]
