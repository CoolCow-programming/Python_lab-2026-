from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.unit_of_work import transaction
from ..domain.analysis import AnalysisReport
from ..domain.job import AnalysisJob, JobStatus


class JobCompletionService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def succeed(
        self,
        job_id: str,
        report: AnalysisReport,
    ) -> AnalysisJob:
        async with transaction(self._engine) as uow:
            job = await uow.jobs.get_for_update(job_id)

            if job is None:
                raise KeyError(job_id)

            if job.status != JobStatus.RUNNING:
                raise ValueError(
                    "Завершить можно только running-задание"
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

            finished = job.transition(
                JobStatus.SUCCEEDED
            )

            await uow.reports.add(job_id, report)
            await uow.jobs.update(finished)

            return finished

    async def finish(
        self,
        job_id: str,
        status: JobStatus,
        *,
        error: str | None = None,
    ) -> AnalysisJob:
        if status not in {
            JobStatus.FAILED,
            JobStatus.CANCELLED,
            JobStatus.TIMED_OUT,
        }:
            raise ValueError(
                "Недопустимый статус завершения"
            )

        async with transaction(self._engine) as uow:
            job = await uow.jobs.get_for_update(job_id)

            if job is None:
                raise KeyError(job_id)

            finished = job.transition(status)

            await uow.jobs.update(
                finished,
                error=error,
            )

            return finished