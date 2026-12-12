
from dataclasses import dataclass, field, replace
from datetime import datetime, UTC
from enum import StrEnum


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


TERMINAL_STATUSES = frozenset({
    JobStatus.SUCCEEDED,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
    JobStatus.TIMED_OUT,
})

ALLOWED_TRANSITIONS = {
    JobStatus.PENDING: frozenset({
        JobStatus.RUNNING,
        JobStatus.CANCELLED,
    }),
    JobStatus.RUNNING: TERMINAL_STATUSES,
}


@dataclass(frozen=True, slots=True)
class AnalysisJob:
    job_id: str
    submission_id: str
    submission_hash: str
    analyzer_id: str
    config_hash: str

    status: JobStatus = JobStatus.PENDING
    attempt_no: int = 1

    created_at: datetime = field(
        default_factory=lambda: datetime.now(UTC)
    )
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    def can_transition(self, status: JobStatus) -> bool:
        return status in ALLOWED_TRANSITIONS.get(
            self.status, frozenset()
        )

    def transition(self, status: JobStatus) -> "AnalysisJob":
        if not self.can_transition(status):
            raise ValueError(
                f"Недопустимый переход: {self.status} -> {status}"
            )

        now = datetime.now(UTC)

        return replace(
            self,
            status=status,
            started_at=(
                now if status == JobStatus.RUNNING
                else self.started_at
            ),
            finished_at=(
                now if status in TERMINAL_STATUSES
                else None
            ),
        )

