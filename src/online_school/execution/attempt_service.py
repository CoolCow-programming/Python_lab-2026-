from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.unit_of_work import transaction
from ..domain.attempt import AttemptStatus, ExecutionAttempt
from ..domain.job import JobStatus


class ExecutionAttemptService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def start(
        self,
        job_id: str,
    ) -> ExecutionAttempt:
        async with transaction(self._engine) as uow:
            job = await uow.jobs.get_for_update(job_id)

            if job is None:
                raise KeyError(job_id)

            if job.status not in {
                JobStatus.PENDING,
                JobStatus.RUNNING,
            }:
                raise ValueError(
                    "Задание уже завершено"
                )

            history = await uow.attempts.get_by_job_id(
                job_id
            )

            if any(
                attempt.status == AttemptStatus.RUNNING
                for attempt in history
            ):
                raise RuntimeError(
                    "У задания уже есть активная попытка"
                )

            if job.status == JobStatus.PENDING:
                running = job.transition(JobStatus.RUNNING)

                await uow.jobs.update(
                    running,
                    expected_status=JobStatus.PENDING,
                )

            attempt_no = await uow.attempts.next_attempt_no(
                job_id
            )

            attempt = ExecutionAttempt(
                job_id=job_id,
                attempt_no=attempt_no,
            )

            await uow.attempts.add(attempt)

            return attempt

    async def finish(
        self,
        job_id: str,
        attempt_id: str,
        status: AttemptStatus,
        *,
        error_code: str | None = None,
    ) -> ExecutionAttempt:
        if status not in {
            AttemptStatus.FAILED,
            AttemptStatus.TIMED_OUT,
        }:
            raise ValueError(
                "Недопустимый статус промежуточной попытки"
            )

        async with transaction(self._engine) as uow:
            job = await uow.jobs.get_for_update(job_id)

            if job is None:
                raise KeyError(job_id)

            if job.status != JobStatus.RUNNING:
                raise ValueError(
                    "Задание не находится в статусе running"
                )

            attempt = await uow.attempts.get(attempt_id)

            if attempt is None or attempt.job_id != job_id:
                raise KeyError(attempt_id)

            return await uow.attempts.finish(
                attempt_id,
                status,
                error_code=error_code,
            )

    async def get_history(
        self,
        job_id: str,
    ) -> list[ExecutionAttempt]:
        async with transaction(self._engine) as uow:
            return await uow.attempts.get_by_job_id(job_id)
