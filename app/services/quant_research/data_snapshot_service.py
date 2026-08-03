from datetime import date
from typing import Any, Iterable


class DataSnapshotService:
    def build_snapshot_securities(
        self, securities: Iterable[dict[str, Any]], signal_date: date
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        included: list[dict[str, Any]] = []
        exclusions: dict[str, int] = {}

        for security in securities:
            close = security.get("close")
            financial_record = self.select_financial_record(
                security.get("financial_records", []), signal_date
            )
            if close is None or close <= 0 or financial_record is None:
                exclusions["missing_required_data"] = (
                    exclusions.get("missing_required_data", 0) + 1
                )
                continue

            included.append(
                {
                    "code": security["code"],
                    "close": close,
                    "roe": financial_record["roe"],
                }
            )

        return included, exclusions

    @staticmethod
    def select_financial_record(
        records: Iterable[dict[str, Any]], signal_date: date
    ) -> dict[str, Any] | None:
        eligible_records = [
            record
            for record in records
            if date.fromisoformat(record["ann_date"]) <= signal_date
        ]
        if not eligible_records:
            return None
        return max(eligible_records, key=lambda record: record["ann_date"])
