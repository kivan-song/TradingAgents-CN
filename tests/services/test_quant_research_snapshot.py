from datetime import date

from app.services.quant_research.data_snapshot_service import DataSnapshotService


def test_snapshot_uses_latest_financial_record_announced_by_signal_date():
    service = DataSnapshotService()
    records = [
        {"ann_date": "2024-03-20", "roe": 9.1},
        {"ann_date": "2024-04-30", "roe": 12.4},
    ]

    selected = service.select_financial_record(records, date(2024, 3, 31))

    assert selected == {"ann_date": "2024-03-20", "roe": 9.1}


def test_snapshot_excludes_securities_without_price_or_announced_financials():
    service = DataSnapshotService()
    securities, exclusions = service.build_snapshot_securities(
        [
            {
                "code": "600000",
                "close": 10.0,
                "financial_records": [{"ann_date": "2024-03-20", "roe": 9.1}],
            },
            {
                "code": "600001",
                "close": None,
                "financial_records": [{"ann_date": "2024-03-20", "roe": 9.1}],
            },
            {
                "code": "600002",
                "close": 8.0,
                "financial_records": [{"ann_date": "2024-04-20", "roe": 7.3}],
            },
        ],
        date(2024, 3, 31),
    )

    assert securities == [{"code": "600000", "close": 10.0, "roe": 9.1}]
    assert exclusions == {"missing_required_data": 2}
