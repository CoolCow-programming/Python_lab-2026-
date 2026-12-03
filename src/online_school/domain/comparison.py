from dataclasses import dataclass
from typing import Literal

from .analysis import Evidence


ComparisonStatus = Literal[
    "ok",
    "insufficient_data",
    "invalid_code",
]


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    first_submission_id: str
    second_submission_id: str
    assignment_id: str
    score: float | None
    status: ComparisonStatus
    intersection_size:  int
    union_size: int
    evidence: tuple[Evidence, ...]
    explanation: str
    template_evidence: tuple[Evidence, ...] = ()
