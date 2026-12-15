from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.models import (
    analysis_jobs,
    execution_attempts,
)
from ..domain.job import JobStatus


class ExecutionMetricsService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def collect(self) -> dict:
        async with self._engine.connect() as connection:
            statuses_result = await connection.execute(
                select(
                    analysis_jobs.c.status,
                    func.count(),
                ).group_by(analysis_jobs.c.status)
            )

            statuses = {
                status.value: 0
                for status in JobStatus
            }

            for status, count in statuses_result:
                statuses[status] = count

            duration_result = await connection.execute(
                select(
                    func.avg(
                        func.extract(
                            "epoch",
                            analysis_jobs.c.finished_at
                            - analysis_jobs.c.started_at,
                        ) * 1000
                    )
                ).where(
                    analysis_jobs.c.started_at.is_not(None),
                    analysis_jobs.c.finished_at.is_not(None),
                )
            )

            average_duration = duration_result.scalar()

            retries_result = await connection.execute(
                select(func.count())
                .select_from(execution_attempts)
                .where(
                    execution_attempts.c.attempt_no > 1
                )
            )

            retries = retries_result.scalar_one()

        return {
            "total_jobs": sum(statuses.values()),
            "jobs_by_status": statuses,
            "average_duration_ms": (
                round(float(average_duration), 2)
                if average_duration is not None
                else None
            ),
            "total_retries": retries,
        }
