from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from .submission_repository import PostgreSQLSubmissionRepository
from .job_repository import PostgreSQLJobRepository
from .report_repository import PostgreSQLReportRepository


@dataclass(frozen=True, slots=True)
class UnitOfWork:
    submissions: PostgreSQLSubmissionRepository
    jobs: PostgreSQLJobRepository
    reports: PostgreSQLReportRepository


@asynccontextmanager
async def transaction(
    engine: AsyncEngine,
) -> AsyncIterator[UnitOfWork]:
    async with engine.begin() as connection:
        yield UnitOfWork(
            submissions=PostgreSQLSubmissionRepository(
                connection
            ),
            jobs=PostgreSQLJobRepository(connection),
            reports=PostgreSQLReportRepository(connection),
        )