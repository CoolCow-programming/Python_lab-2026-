from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.unit_of_work import transaction
from ..domain.analysis import AnalysisContext
from ..domain.job import AnalysisJob, JobStatus
from ..domain.models import Submission
from ..domain.attempt import AttemptStatus
from .logging import log_attempt

RESTART_ERROR = "Выполнение прервано перезапуском приложения"


@dataclass(frozen=True, slots=True)
class RecoveredJob:
    job: AnalysisJob
    submission: Submission
    context: AnalysisContext
    analyzer_version: str


@dataclass(frozen=True, slots=True)
class RecoveryResult:
    pending: tuple[RecoveredJob, ...]
    interrupted: tuple[AnalysisJob, ...]


class JobRecoveryService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def recover(self) -> RecoveryResult:
        pending = []
        interrupted = []

        async with transaction(self._engine) as uow:
            jobs = await uow.jobs.get_unfinished()

            for job in jobs:
                if job.status == JobStatus.RUNNING:
                    history = await uow.attempts.get_by_job_id(
                        job.job_id
                    )

                    for attempt in history:
                        if attempt.status == AttemptStatus.RUNNING:
                            interrupted_attempt = await uow.attempts.finish(
                                attempt.attempt_id,
                                AttemptStatus.INTERRUPTED,
                                error_code="PROCESS_RESTART",
                            )

                            version = await uow.jobs.get_analyzer_version(
                                job.job_id
                            )

                            log_attempt(interrupted_attempt, version)

                    failed = job.transition(JobStatus.FAILED)

                    await uow.jobs.update(
                        failed,
                        error=RESTART_ERROR,
                    )

                    interrupted.append(failed)

                elif job.status == JobStatus.PENDING:
                    submission = await uow.submissions.get(
                        job.submission_id
                    )

                    context = await uow.jobs.get_context(
                        job.job_id
                    )

                    version = await uow.jobs.get_analyzer_version(
                        job.job_id
                    )

                    if (
                        submission is None
                        or context is None
                        or version is None
                    ):
                        raise RuntimeError(
                            "Невозможно восстановить "
                            f"задание {job.job_id}"
                        )

                    pending.append(
                        RecoveredJob(
                            job=job,
                            submission=submission,
                            context=context,
                            analyzer_version=version,
                        )
                    )

        return RecoveryResult(
            pending=tuple(pending),
            interrupted=tuple(interrupted),
        )