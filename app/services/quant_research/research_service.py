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
