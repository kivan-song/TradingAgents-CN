from datetime import date

from app.services.quant_research.universe_service import UniverseService


def test_universe_excludes_growth_boards_st_new_listings_and_suspensions():
    eligible, exclusions = UniverseService().build(
        [
            {"code": "600000", "name": "浦发银行", "list_date": "2010-01-01", "suspended": False},
            {"code": "300001", "name": "创业板样本", "list_date": "2010-01-01", "suspended": False},
            {"code": "688001", "name": "科创板样本", "list_date": "2010-01-01", "suspended": False},
            {"code": "600001", "name": "*ST 样本", "list_date": "2010-01-01", "suspended": False},
            {"code": "600002", "name": "新上市样本", "list_date": "2024-01-01", "suspended": False},
            {"code": "600003", "name": "停牌样本", "list_date": "2010-01-01", "suspended": True},
        ],
        date(2024, 6, 28),
    )

    assert [security["code"] for security in eligible] == ["600000"]
    assert exclusions == {
        "excluded_board": 2,
        "st": 1,
        "listing_age": 1,
        "suspended": 1,
    }


def test_universe_accepts_tushare_compact_listing_dates():
    eligible, exclusions = UniverseService().build(
        [
            {
                "code": "000001",
                "name": "平安银行",
                "list_date": "19910403",
                "suspended": False,
            }
        ],
        date(2026, 4, 30),
    )

    assert [security["code"] for security in eligible] == ["000001"]
    assert exclusions == {}
