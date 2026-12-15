from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4


class DecisionOutcome(StrEnum):
    NO_ISSUE = "no_issue"
    NEEDS_CLARIFICATION = "needs_clarification"
    POLICY_VIOLATION = "policy_violation"


@dataclass(frozen=True, slots=True)
class TeacherDecision:
    report_id: str
    teacher_id: str
    outcome: DecisionOutcome
    rationale: str = ""

    decision_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    created_at: datetime = field(
        default_factory=lambda: datetime.now(UTC)
    )

    def __post_init__(self) -> None:
        if not self.decision_id.strip():
            raise ValueError("decision_id не должен быть пустым")

        if not self.report_id.strip():
            raise ValueError("report_id не должен быть пустым")

        if not self.teacher_id.strip():
            raise ValueError("teacher_id не должен быть пустым")

        if not isinstance(self.outcome, DecisionOutcome):
            raise ValueError("Недопустимый outcome")

        if (
            self.outcome == DecisionOutcome.POLICY_VIOLATION
            and not self.rationale.strip()
        ):
            raise ValueError(
                "Для policy_violation необходимо обоснование"
            )