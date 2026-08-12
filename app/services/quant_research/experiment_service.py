"""不可变实验定义与横向可比性规则。"""

import hashlib
import json
from uuid import uuid4


class ExperimentService:
    comparable_fields = (
        "strategy_id",
        "start_date",
        "end_date",
        "frequency",
        "top_n",
        "initial_cash",
        "universe_mode",
        "execution_rules_version",
        "corporate_action_mode",
        "data_version",
    )

    @staticmethod
    def definition_hash(definition: dict) -> str:
        payload = json.dumps(
            definition, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def create(self, definition: dict) -> dict:
        immutable_definition = json.loads(
            json.dumps(definition, ensure_ascii=False, sort_keys=True, default=str)
        )
        return {
            "experiment_id": str(uuid4()),
            "definition_hash": self.definition_hash(immutable_definition),
            "definition": immutable_definition,
        }

    def assert_comparable(self, left: dict, right: dict) -> None:
        left_definition = left.get("definition", left)
        right_definition = right.get("definition", right)
        for field in self.comparable_fields:
            if left_definition.get(field) != right_definition.get(field):
                raise ValueError(f"experiments_not_comparable:{field}")
