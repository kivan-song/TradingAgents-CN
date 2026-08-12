"""开发者维护的策略注册表，策略定义是实验版本的一部分。"""


class StrategyRegistry:
    _strategies = (
        {"id": "a_share_equal_weight_v1", "name": "A股等权基准 v1", "top_n": 30, "initial_cash": 100_000, "frequencies": ["weekly", "monthly"], "execution_rules_version": "raw_open_close_v1", "factors": {}},
        {"id": "a_share_quality_value_momentum_v1", "name": "A股质量价值动量 v1", "top_n": 30, "initial_cash": 100_000, "frequencies": ["weekly", "monthly"], "execution_rules_version": "raw_open_close_v1", "factors": {"quality": ["roe", "operating_cashflow_to_net_income"], "value": ["pe", "pb"], "momentum": ["return_20d", "return_60d"]}},
        {"id": "a_share_quality_value_robust_trend_v2", "name": "A股质量价值稳健趋势 v2", "top_n": 30, "initial_cash": 100_000, "frequencies": ["weekly", "monthly"], "execution_rules_version": "raw_open_close_v1", "factors": {"quality": 0.35, "value": 0.30, "robust_trend": 0.20, "low_volatility": 0.15, "short_term_heat": "exclude_top_5_percent"}},
        {"id": "a_share_defensive_multifactor_v3", "name": "A股防守型多因子 v3", "top_n": 10, "initial_cash": 100_000, "frequencies": ["weekly"], "execution_rules_version": "raw_open_close_v1", "factors": {"quality": 0.30, "robust_trend": 0.30, "low_volatility": 0.25, "value": 0.15, "short_term_heat": "exclude_top_5_percent"}, "portfolio_constraints": {"entry_rank": 10, "hold_rank": 15, "max_replacements": 3, "max_stock_weight": 0.12, "max_industry_weight": 0.30, "weighting": "inverse_volatility_60d"}},
    )

    def list(self) -> list[dict]:
        return [dict(strategy) for strategy in self._strategies]

    def get(self, strategy_id: str) -> dict:
        for strategy in self._strategies:
            if strategy["id"] == strategy_id:
                return dict(strategy)
        raise ValueError(f"unsupported_strategy:{strategy_id}")
