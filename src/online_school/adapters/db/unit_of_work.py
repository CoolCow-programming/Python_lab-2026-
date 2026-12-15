from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from .submission_repository import PostgreSQLSubmissionRepository
from .job_repository import PostgreSQLJobRepository
from .decision_repository import PostgreSQLTeacherDecisionRepository
from .report_repository import PostgreSQLReportRepository
from .attempt_repository import PostgreSQLExecutionAttemptRepository


@dataclass(frozen=True, slots=True)
class UnitOfWork:
    submissions: PostgreSQLSubmissionRepository
    jobs: PostgreSQLJobRepository
    reports: PostgreSQLReportRepository
    attempts: PostgreSQLExecutionAttemptRepository
    decisions: PostgreSQLTeacherDecisionRepository


@asynccontextmanager
async def transaction(
    engine: AsyncEngine,
) -> AsyncGenerator[UnitOfWork, None]:
    async with engine.begin() as connection:
        yield UnitOfWork(
            submissions=PostgreSQLSubmissionRepository(connection),
            jobs=PostgreSQLJobRepository(connection),
            reports=PostgreSQLReportRepository(connection),
            attempts=PostgreSQLExecutionAttemptRepository(connection),
            decisions=PostgreSQLTeacherDecisionRepository(connection),
        )
