from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4


class AttemptStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, slots=True)
class ExecutionAttempt:
    job_id: str
    attempt_no: int

    attempt_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    status: AttemptStatus = AttemptStatus.RUNNING

    started_at: datetime = field(
        default_factory=lambda: datetime.now(UTC)
    )

    finished_at: datetime | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        if not self.job_id.strip():
            raise ValueError("job_id не может быть пустым")

        if type(self.attempt_no) is not int or self.attempt_no < 1:
            raise ValueError("attempt_no должен быть целым числом >= 1")

    @property
    def duration_ms(self) -> float | None:
        if self.finished_at is None:
            return None

        return (
            self.finished_at - self.started_at
        ).total_seconds() * 1000
