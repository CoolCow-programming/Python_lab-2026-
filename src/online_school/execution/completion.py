from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.unit_of_work import UnitOfWork, transaction
from ..domain.analysis import AnalysisReport
from ..domain.attempt import AttemptStatus
from ..domain.job import AnalysisJob, JobStatus


class JobCompletionService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @staticmethod
    async def _finish_attempt(
        uow: UnitOfWork,
        job_id: str,
        status: AttemptStatus,
        *,
        attempt_id: str | None = None,
        error_code: str | None = None,
    ) -> None:
        history = await uow.attempts.get_by_job_id(job_id)

        running = [
            attempt
            for attempt in history
            if attempt.status == AttemptStatus.RUNNING
        ]

        if len(running) > 1:
            raise RuntimeError(
                "Обнаружено несколько активных попыток"
            )

        if attempt_id is not None:
            if (
                not running
                or running[0].attempt_id != attempt_id
            ):
                raise ValueError(
                    "Попытка не соответствует заданию"
                )

        if running:
            await uow.attempts.finish(
                running[0].attempt_id,
                status,
                error_code=error_code,
            )

    async def succeed(
        self,
        job_id: str,
        report: AnalysisReport,
        *,
        attempt_id: str | None = None,
    ) -> AnalysisJob:
        async with transaction(self._engine) as uow:
            job = await uow.jobs.get_for_update(job_id)

            if job is None:
                raise KeyError(job_id)

            if job.status not in {
                JobStatus.RUNNING,
                JobStatus.SUCCEEDED,
            }:
                raise ValueError(
                    "Недопустимый статус задания"
                )

            version = await uow.jobs.get_analyzer_version(
                job_id
            )

            submission = await uow.submissions.get(
                job.submission_id
            )

            if submission is None:
                raise KeyError(job.submission_id)

            if (
                report.submission_id != job.submission_id
                or report.submission_hash != job.submission_hash
                or report.analyzer_id != job.analyzer_id
                or report.config_hash != job.config_hash
                or report.analyzer_version != version
                or report.assignment_id != submission.assignment_id
            ):
                raise ValueError(
                    "Отчёт не соответствует заданию"
                )

            if job.status == JobStatus.SUCCEEDED:
                existing = await uow.reports.get_by_job_id(
                    job_id
                )

                if existing is None:
                    raise RuntimeError(
                        "У завершённого задания отсутствует отчёт"
                    )

                if attempt_id is not None:
                    attempt = await uow.attempts.get(
                        attempt_id
                    )

                    if (
                        attempt is None
                        or attempt.job_id != job_id
                        or attempt.status != AttemptStatus.SUCCEEDED
                    ):
                        raise ValueError(
                            "Попытка не соответствует завершённому заданию"
                        )

                return job
            
            await self._finish_attempt(
                uow,
                job_id,
                AttemptStatus.SUCCEEDED,
                attempt_id=attempt_id,
            )

            finished = job.transition(JobStatus.SUCCEEDED)

            await uow.reports.add(job_id, report)
            await uow.jobs.update(finished)

            return finished

    async def finish(
        self,
        job_id: str,
        status: JobStatus,
        *,
        error: str | None = None,
        attempt_id: str | None = None,
        error_code: str | None = None,
    ) -> AnalysisJob:
        attempt_statuses = {
            JobStatus.FAILED: AttemptStatus.FAILED,
            JobStatus.CANCELLED: AttemptStatus.CANCELLED,
            JobStatus.TIMED_OUT: AttemptStatus.TIMED_OUT,
        }

        if status not in attempt_statuses:
            raise ValueError(
                "Недопустимый статус завершения"
            )

        async with transaction(self._engine) as uow:
            job = await uow.jobs.get_for_update(job_id)

            if job is None:
                raise KeyError(job_id)

            finished = job.transition(status)

            await self._finish_attempt(
                uow,
                job_id,
                attempt_statuses[status],
                attempt_id=attempt_id,
                error_code=error_code,
            )

            await uow.jobs.update(
                finished,
                error=error,
            )

            return finished