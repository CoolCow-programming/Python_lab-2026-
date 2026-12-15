from typing import Self

from pydantic import BaseModel, ConfigDict, model_validator

from ..domain.decision import DecisionOutcome


class TeacherDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: DecisionOutcome
    rationale: str = ""

    @model_validator(mode="after")
    def validate_rationale(self) -> Self:
        if (
            self.outcome == DecisionOutcome.POLICY_VIOLATION
            and not self.rationale.strip()
        ):
            raise ValueError(
                "Для policy_violation необходимо обоснование"
            )

        return self