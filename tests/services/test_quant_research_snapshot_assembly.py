from datetime import date, timedelta

import pytest

from app.services.quant_research.data_snapshot_service import DataSnapshotService


def test_snapshot_assembly_uses_only_announced_financials_and_calculates_momentum():
    closes = [
        {
            "symbol": "600000",
            "trade_date": (date(2024, 1, 1) + timedelta(days=index)).isoformat(),
            "close": float(index + 1),
            "pe": 10.0,
            "pb": 1.2,
        }
        for index in range(61)
    ]

    securities, exclusions = DataSnapshotService().assemble_snapshot(
        basics=[
            {
                "code": "600000",
                "name": "浦发银行",
                "list_date": "1999-11-10",
                "industry": "银行",
                "industry_as_of_date": "2024-03-01",
            }
        ],
        quote_history=closes,
        financial_records=[
            {"symbol": "600000", "ann_date": "2024-02-20", "roe": 8.0, "n_cashflow_act": 200.0, "net_income": 100.0},
            {"symbol": "600000", "ann_date": "2024-03-10", "roe": 99.0, "n_cashflow_act": 200.0, "net_income": 100.0},
        ],
        signal_date=date(2024, 3, 1),
    )

    assert exclusions == {}
    assert {
        key: value
        for key, value in securities[0].items()
        if key not in {"robust_trend_return", "return_10d", "ma20_deviation", "volatility_60d"}
    } | {"return_20d": 0, "return_60d": 0} == {
        "code": "600000", "name": "浦发银行", "list_date": "1999-11-10",
        "industry": "银行",
        "suspended": False, "close": 61.0, "pe": 10.0, "pb": 1.2,
        "roe": 8.0, "operating_cashflow_to_net_income": 2.0,
        "return_20d": 0, "return_60d": 0,
    }
    assert securities[0]["robust_trend_return"] == pytest.approx(5000.0)
    assert securities[0]["return_10d"] == pytest.approx((61 / 51 - 1) * 100)
    assert securities[0]["return_20d"] == pytest.approx((61 / 41 - 1) * 100)
    assert securities[0]["return_60d"] == pytest.approx((61 / 1 - 1) * 100)


def test_snapshot_assembly_does_not_use_industry_updated_after_signal_date():
    closes = [
        {
            "symbol": "600000",
            "trade_date": (date(2024, 1, 1) + timedelta(days=index)).isoformat(),
            "close": float(index + 1),
            "pe": 10.0,
            "pb": 1.2,
        }
        for index in range(61)
    ]

    securities, exclusions = DataSnapshotService().assemble_snapshot(
        basics=[
            {
                "code": "600000",
                "name": "浦发银行",
                "list_date": "1999-11-10",
                "industry": "房地产",
                "industry_as_of_date": "2024-03-02",
            }
        ],
        quote_history=closes,
        financial_records=[
            {
                "symbol": "600000",
                "ann_date": "2024-02-20",
                "roe": 8.0,
                "n_cashflow_act": 200.0,
                "net_income": 100.0,
            }
        ],
        signal_date=date(2024, 3, 1),
    )

    assert exclusions == {}
    assert securities[0]["industry"] == "未知"


def test_snapshot_assembly_does_not_use_industry_without_verifiable_as_of_date():
    closes = [
        {
            "symbol": "600000",
            "trade_date": (date(2024, 1, 1) + timedelta(days=index)).isoformat(),
            "close": float(index + 1),
            "pe": 10.0,
            "pb": 1.2,
        }
        for index in range(61)
    ]

    securities, exclusions = DataSnapshotService().assemble_snapshot(
        basics=[
            {
                "code": "600000",
                "name": "浦发银行",
                "list_date": "1999-11-10",
                "industry": "房地产",
            }
        ],
        quote_history=closes,
        financial_records=[
            {
                "symbol": "600000",
                "ann_date": "2024-02-20",
                "roe": 8.0,
                "n_cashflow_act": 200.0,
                "net_income": 100.0,
            }
        ],
        signal_date=date(2024, 3, 1),
    )

    assert exclusions == {}
    assert securities[0]["industry"] == "未知"


def test_snapshot_assembly_uses_qfq_close_for_momentum_when_available():
    closes = [
        {
            "symbol": "600000",
            "trade_date": (date(2024, 1, 1) + timedelta(days=index)).isoformat(),
            "close": 10.0,
            "qfq_close": float(index + 1),
            "pe": 10.0,
            "pb": 1.2,
        }
        for index in range(61)
    ]

    securities, exclusions = DataSnapshotService().assemble_snapshot(
        basics=[{"code": "600000", "name": "浦发银行", "list_date": "1999-11-10"}],
        quote_history=closes,
        financial_records=[
            {"symbol": "600000", "ann_date": "2024-02-20", "roe": 8.0, "n_cashflow_act": 200.0, "net_income": 100.0},
        ],
        signal_date=date(2024, 3, 1),
    )

    assert exclusions == {}
    assert securities[0]["close"] == 10.0
    assert securities[0]["industry"] == "未知"
    assert securities[0]["return_20d"] == pytest.approx((61 / 41 - 1) * 100)
    assert securities[0]["return_60d"] == pytest.approx((61 / 1 - 1) * 100)
