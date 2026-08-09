from datetime import date

from app.models.quant_research import RebalanceFrequency
from app.services.quant_research.research_calendar_service import ResearchCalendarService


def test_month_end_signal_date_maps_to_next_open_session():
    service = ResearchCalendarService(
        [
            date(2024, 1, 29),
            date(2024, 1, 31),
            date(2024, 2, 1),
        ]
    )

    plans = service.plan_rebalances(
        date(2024, 1, 1), date(2024, 1, 31), RebalanceFrequency.MONTHLY
    )

    assert [(plan.signal_date, plan.execution_date) for plan in plans] == [
        (date(2024, 1, 31), date(2024, 2, 1))
    ]


def test_weekly_plan_uses_last_open_session_and_omits_signal_without_execution():
    service = ResearchCalendarService(
        [
            date(2024, 1, 4),
            date(2024, 1, 5),
            date(2024, 1, 8),
            date(2024, 1, 12),
        ]
    )

    plans = service.plan_rebalances(
        date(2024, 1, 1), date(2024, 1, 12), RebalanceFrequency.WEEKLY
    )

    assert [(plan.signal_date, plan.execution_date) for plan in plans] == [
        (date(2024, 1, 5), date(2024, 1, 8))
    ]
