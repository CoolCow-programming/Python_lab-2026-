import asyncio
from dataclasses import dataclass
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.unit_of_work import transaction
from ..domain.analysis import (
    AnalysisContext,
    analysis_config_hash,
)
from ..domain.hashing import submission_hash
from ..domain.job import AnalysisJob

from .idempotency import IdempotencyConflictError
from .executor import QueueFullError

@dataclass(frozen=True, slots=True)
class JobSubmissionResult:
    job: AnalysisJob
    created: bool


class JobSubmissionService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._lock = asyncio.Lock()

    async def submit(
        self,
        submission_id: str,
        analyzer_id: str,
        analyzer_version: str,
        context: AnalysisContext,
        idempotency_key: str,
        *,
        allow_create: bool = True,
    ) -> JobSubmissionResult:
        if not idempotency_key.strip():
            raise ValueError(
                "Ключ идемпотентности не может быть пустым"
            )

        async with self._lock:
            async with transaction(self._engine) as uow:
                submission = await uow.submissions.get(
                    submission_id
                )

                if submission is None:
                    raise KeyError(submission_id)

                if (
                    context.assignment.assignment_id
                    != submission.assignment_id
                ):
                    raise ValueError(
                        "Контекст не соответствует сдаче"
                    )

                current_submission_hash = submission_hash(
                    submission
                )

                current_config_hash = analysis_config_hash(
                    context,
                    analyzer_id,
                    analyzer_version,
                )

                existing = (
                    await uow.jobs.get_by_idempotency_key(
                        idempotency_key
                    )
                )

                if existing is not None:
                    if (
                        existing.submission_id != submission_id
                        or existing.submission_hash
                        != current_submission_hash
                        or existing.analyzer_id != analyzer_id
                        or existing.config_hash
                        != current_config_hash
                    ):
                        raise IdempotencyConflictError(
                            "Ключ уже использован "
                            "с другими параметрами"
                        )

                    return JobSubmissionResult(
                        job=existing,
                        created=False,
                    )
                if not allow_create:
                    raise QueueFullError(
                        "Очередь анализа переполнена"
                    )
                attempt_no = await uow.jobs.next_attempt_no(
                    submission_id=submission_id,
                    analyzer_id=analyzer_id,
                    config_hash=current_config_hash,
                )

                job = AnalysisJob(
                    job_id=str(uuid4()),
                    submission_id=submission_id,
                    submission_hash=current_submission_hash,
                    analyzer_id=analyzer_id,
                    config_hash=current_config_hash,
                    attempt_no=attempt_no,
                )

                await uow.jobs.add(
                    job,
                    idempotency_key=idempotency_key,
                    analyzer_version=analyzer_version,
                    context=context,
                )

                return JobSubmissionResult(
                    job=job,
                    created=True,
                )