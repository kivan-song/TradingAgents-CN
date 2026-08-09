from datetime import date
from typing import Any, Iterable


class UniverseService:
    @staticmethod
    def build(
        securities: Iterable[dict[str, Any]], as_of: date
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        eligible: list[dict[str, Any]] = []
        exclusions: dict[str, int] = {}

        for security in securities:
            reason = UniverseService._exclusion_reason(security, as_of)
            if reason:
                exclusions[reason] = exclusions.get(reason, 0) + 1
            else:
                eligible.append(security)

        return eligible, exclusions

    @staticmethod
    def _exclusion_reason(security: dict[str, Any], as_of: date) -> str | None:
        code = str(security["code"])
        if code.startswith(("300", "688")):
            return "excluded_board"
        if "ST" in str(security.get("name", "")).upper():
            return "st"
        if security.get("suspended"):
            return "suspended"

        list_date = UniverseService._parse_listing_date(security["list_date"])
        if (as_of - list_date).days < 365:
            return "listing_age"
        return None

    @staticmethod
    def _parse_listing_date(value: Any) -> date:
        date_text = str(value)
        if len(date_text) == 8 and date_text.isdigit():
            return date(int(date_text[:4]), int(date_text[4:6]), int(date_text[6:]))
        return date.fromisoformat(date_text)
