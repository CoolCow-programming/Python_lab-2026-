from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from ...domain.analysis import AnalysisContext
from ...domain.job import AnalysisJob, JobStatus

from .mappers import context_to_dict, context_from_dict
from .models import analysis_jobs


class PostgreSQLJobRepository:
    def __init__(self, connection: AsyncConnection) -> None:
        self._connection = connection

    @staticmethod
    def _to_job(row) -> AnalysisJob:
        return AnalysisJob(
            job_id=row["job_id"],
            submission_id=row["submission_id"],
            submission_hash=row["submission_hash"],
            analyzer_id=row["analyzer_id"],
            config_hash=row["config_hash"],
            status=JobStatus(row["status"]),
            attempt_no=row["attempt_no"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
        )

    async def add(
        self,
        job: AnalysisJob,
        *,
        idempotency_key: str,
        analyzer_version: str,
        context: AnalysisContext,
    ) -> None:
        statement = insert(analysis_jobs).values(
            job_id=job.job_id,
            submission_id=job.submission_id,
            submission_hash=job.submission_hash,
            analyzer_id=job.analyzer_id,
            analyzer_version=analyzer_version,
            config_hash=job.config_hash,
            context=context_to_dict(context),
            idempotency_key=idempotency_key,
            status=job.status.value,
            attempt_no=job.attempt_no,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
            error=None,
        )

        await self._connection.execute(statement)

    async def get(
        self,
        job_id: str,
    ) -> AnalysisJob | None:
        statement = select(analysis_jobs).where(
            analysis_jobs.c.job_id == job_id
        )

        result = await self._connection.execute(statement)
        row = result.mappings().one_or_none()

        if row is None:
            return None

        return self._to_job(row)
    
    async def get_for_update(
        self,
        job_id: str,
    ) -> AnalysisJob | None:
        statement = (
            select(analysis_jobs)
            .where(
                analysis_jobs.c.job_id == job_id
            )
            .with_for_update()
        )

        result = await self._connection.execute(
            statement
        )

        row = result.mappings().one_or_none()

        if row is None:
            return None

        return self._to_job(row)

    async def get_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> AnalysisJob | None:
        statement = select(analysis_jobs).where(
            analysis_jobs.c.idempotency_key == idempotency_key
        )

        result = await self._connection.execute(statement)
        row = result.mappings().one_or_none()

        if row is None:
            return None

        return self._to_job(row)

    async def update(
        self,
        job: AnalysisJob,
        *,
        error: str | None = None,
        expected_status: JobStatus | None = None,
    ) -> None:
        current = await self.get_for_update(
            job.job_id
        )

        if current is None:
            raise KeyError(job.job_id)

        if (
            expected_status is not None
            and current.status != expected_status
        ):
            raise RuntimeError(
                "Состояние задания уже изменилось"
            )

        if not current.can_transition(job.status):
            raise ValueError(
                f"Недопустимый переход: "
                f"{current.status} -> {job.status}"
            )

        statement = (
            update(analysis_jobs)
            .where(
                analysis_jobs.c.job_id == job.job_id,
                analysis_jobs.c.status
                == current.status.value,
            )
            .values(
                status=job.status.value,
                started_at=job.started_at,
                finished_at=job.finished_at,
                error=error,
            )
            .returning(analysis_jobs.c.job_id)
        )

        result = await self._connection.execute(
            statement
        )

        if result.scalar_one_or_none() is None:
            raise RuntimeError(
                "Состояние задания уже изменилось"
            )

    async def get_error(
        self,
        job_id: str,
    ) -> str | None:
        statement = select(analysis_jobs.c.error).where(
            analysis_jobs.c.job_id == job_id
        )

        result = await self._connection.execute(statement)

        return result.scalar_one_or_none()

    async def get_context(
        self,
        job_id: str,
    ) -> AnalysisContext | None:
        statement = select(analysis_jobs.c.context).where(
            analysis_jobs.c.job_id == job_id
        )

        result = await self._connection.execute(statement)
        payload = result.scalar_one_or_none()

        if payload is None:
            return None

        return context_from_dict(payload)

    async def get_analyzer_version(
        self,
        job_id: str,
    ) -> str | None:
        statement = select(
            analysis_jobs.c.analyzer_version
        ).where(
            analysis_jobs.c.job_id == job_id
        )

        result = await self._connection.execute(statement)

        return result.scalar_one_or_none()

    async def all(self) -> tuple[AnalysisJob, ...]:
        statement = select(analysis_jobs).order_by(
            analysis_jobs.c.created_at,
            analysis_jobs.c.job_id,
        )

        result = await self._connection.execute(statement)

        return tuple(
            self._to_job(row)
            for row in result.mappings()
        )

    async def get_unfinished(
        self,
    ) -> tuple[AnalysisJob, ...]:
        statement = (
            select(analysis_jobs)
            .where(
                analysis_jobs.c.status.in_(
                    [
                        JobStatus.PENDING.value,
                        JobStatus.RUNNING.value,
                    ]
                )
            )
            .order_by(
                analysis_jobs.c.created_at,
                analysis_jobs.c.job_id,
            )
        )

        result = await self._connection.execute(statement)

        return tuple(
            self._to_job(row)
            for row in result.mappings()
        )

    async def next_attempt_no(
        self,
        submission_id: str,
        analyzer_id: str,
        config_hash: str,
    ) -> int:
        statement = select(
            func.coalesce(
                func.max(analysis_jobs.c.attempt_no),
                0,
            )
        ).where(
            analysis_jobs.c.submission_id == submission_id,
            analysis_jobs.c.analyzer_id == analyzer_id,
            analysis_jobs.c.config_hash == config_hash,
        )

        result = await self._connection.execute(statement)

        return result.scalar_one() + 1

    async def count(self) -> int:
        statement = select(func.count()).select_from(
            analysis_jobs
        )

        result = await self._connection.execute(statement)

        return result.scalar_one()