import math

import pytest

from app.services.quant_research.portfolio_construction import (
    PortfolioConstraints,
    build_target_weights,
)


def security(code, rank, industry="行业A", volatility=0.1, **extra):
    return {
        "code": code,
        "rank": rank,
        "industry": industry,
        "volatility_60d": volatility,
        **extra,
    }


def test_builder_keeps_top_15_incumbents_and_replaces_at_most_three():
    ranked = [
        security("A", 1),
        security("N1", 2),
        security("N2", 3),
        security("N3", 4),
        security("N4", 5),
        security("B", 12),
        security("C", 13),
        security("D", 14),
        security("E", 16),
        security("F", 17),
    ]

    weights = build_target_weights(
        ranked,
        current_codes={"A", "B", "C", "D", "E", "F"},
        constraints=PortfolioConstraints(max_positions=6),
    )

    assert {"A", "B", "C", "D"} <= set(weights)
    assert len(set(weights) - {"A", "B", "C", "D", "E", "F"}) == 2
    assert "N4" not in weights


def test_builder_replaces_disqualified_holdings_without_using_replacement_limit():
    ranked = [
        security("A", 1),
        security("N1", 2),
        security("N2", 3),
        security("N3", 4),
        security("N4", 5),
        security("N5", 6),
        security("B", 12),
        security("C", 13, eligible=False),
        security("D", 14, tradable=False),
        security("E", 15, volatility=0),
        security("F", 16),
    ]

    weights = build_target_weights(
        ranked,
        current_codes={"A", "B", "C", "D", "E", "F"},
        constraints=PortfolioConstraints(max_positions=6, max_replacements=1),
    )

    assert set(weights) == {"A", "B", "N1"}


def test_builder_exits_all_disqualified_holdings_but_limits_replenishment_to_three():
    ranked = [
        security("D1", 1, eligible=False),
        security("D2", 2, eligible=False),
        security("D3", 3, eligible=False),
        security("D4", 4, eligible=False),
        security("D5", 5, eligible=False),
        security("N1", 6),
        security("N2", 7),
        security("N3", 8),
        security("N4", 9),
        security("N5", 10),
    ]
    current = {"D1", "D2", "D3", "D4", "D5"}

    weights = build_target_weights(
        ranked,
        current_codes=current,
        constraints=PortfolioConstraints(max_positions=5, max_replacements=3),
    )

    assert not (set(weights) & current)
    assert set(weights) == {"N1", "N2", "N3"}
    assert len(set(weights) - current) <= 3


def test_builder_allows_empty_portfolio_to_fill_all_positions_despite_replacement_limit():
    ranked = [security(f"N{index}", index) for index in range(1, 6)]

    weights = build_target_weights(
        ranked,
        current_codes=set(),
        constraints=PortfolioConstraints(max_positions=5, max_replacements=1),
    )

    assert set(weights) == {"N1", "N2", "N3", "N4", "N5"}


def test_builder_gradually_reduces_qualified_holdings_that_exceed_position_limit():
    current_codes = {f"S{index:02d}" for index in range(1, 15)}
    ranked = [security(code, index) for index, code in enumerate(sorted(current_codes), 1)]

    weights = build_target_weights(
        ranked,
        current_codes=current_codes,
        constraints=PortfolioConstraints(max_positions=10, max_replacements=3),
    )

    normal_exits = current_codes - set(weights)
    new_entries = set(weights) - current_codes
    assert normal_exits == {"S12", "S13", "S14"}
    assert not new_entries
    assert len(normal_exits) + len(new_entries) <= 3
    assert len(weights) == 11


def test_builder_builds_empty_portfolio_and_does_not_pad_when_candidates_are_few():
    weights = build_target_weights(
        [security("A", 1), security("B", 2)],
        current_codes=set(),
        constraints=PortfolioConstraints(max_positions=10),
    )

    assert set(weights) == {"A", "B"}
    assert sum(weights.values()) <= 0.24 + 1e-12


def test_builder_applies_stock_and_industry_caps_and_leaves_unallocatable_cash():
    weights = build_target_weights(
        [
            security("A", 1, "金融", 0.05),
            security("B", 2, "金融", 0.10),
            security("C", 3, "金融", 0.20),
            security("D", 4, "科技", 0.10),
        ],
        current_codes=set(),
        constraints=PortfolioConstraints(
            max_positions=4,
            max_stock_weight=0.12,
            max_industry_weight=0.30,
        ),
    )

    assert all(weight <= 0.12 + 1e-12 for weight in weights.values())
    assert sum(weights[code] for code in {"A", "B", "C"}) <= 0.30 + 1e-12
    assert sum(weights.values()) == pytest.approx(0.42)
    assert weights["A"] >= weights["B"] > weights["C"]


def test_builder_uses_unknown_industry_and_filters_invalid_volatility_stably():
    ranked = [
        security("B", 1, None, 0.1),
        security("A", 1, "", 0.1),
        security("BAD_NAN", 2, volatility=math.nan),
        security("BAD_INF", 3, volatility=math.inf),
        security("BAD_ZERO", 4, volatility=0),
    ]

    first = build_target_weights(ranked, set(), PortfolioConstraints(max_positions=5))
    second = build_target_weights(list(reversed(ranked)), set(), PortfolioConstraints(max_positions=5))

    assert list(first) == ["A", "B"]
    assert first == second
    assert sum(first.values()) == pytest.approx(0.24)
