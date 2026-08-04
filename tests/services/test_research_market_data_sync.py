from app.services.historical_data_service import HistoricalDataService


def test_research_daily_document_preserves_raw_prices_and_derives_qfq_prices():
    document = HistoricalDataService.build_research_daily_document(
        "000001",
        {"trade_date": "2026-08-03", "open": 10, "high": 12, "low": 9, "close": 11, "adj_factor": 2},
        latest_adj_factor=4,
    )

    assert document["raw_close"] == 11.0
    assert document["adj_factor"] == 2.0
    assert document["qfq_close"] == 5.5
    assert document["open"] == document["raw_open"]
