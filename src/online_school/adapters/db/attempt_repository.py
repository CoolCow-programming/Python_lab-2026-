from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from ...domain.attempt import AttemptStatus, ExecutionAttempt
from .models import execution_attempts


class PostgreSQLExecutionAttemptRepository:
    def __init__(self, connection: AsyncConnection) -> None:
        self._connection = connection

    @staticmethod
    def _to_attempt(row) -> ExecutionAttempt:
        return ExecutionAttempt(
            attempt_id=row["attempt_id"],
            job_id=row["job_id"],
            attempt_no=row["attempt_no"],
            status=AttemptStatus(row["status"]),
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            error_code=row["error_code"],
        )

    async def add(self, attempt: ExecutionAttempt) -> None:
        if attempt.status != AttemptStatus.RUNNING:
            raise ValueError("Новая попытка должна иметь статус running")

        statement = insert(execution_attempts).values(
            attempt_id=attempt.attempt_id,
            job_id=attempt.job_id,
            attempt_no=attempt.attempt_no,
            status=attempt.status.value,
            started_at=attempt.started_at,
            finished_at=attempt.finished_at,
            error_code=attempt.error_code,
        )

        await self._connection.execute(statement)

    async def get(
        self,
        attempt_id: str,
    ) -> ExecutionAttempt | None:
        statement = select(execution_attempts).where(
            execution_attempts.c.attempt_id == attempt_id
        )

        result = await self._connection.execute(statement)
        row = result.mappings().one_or_none()

        if row is None:
            return None

        return self._to_attempt(row)

    async def get_by_job_id(
        self,
        job_id: str,
    ) -> list[ExecutionAttempt]:
        statement = (
            select(execution_attempts)
            .where(execution_attempts.c.job_id == job_id)
            .order_by(execution_attempts.c.attempt_no)
        )

        result = await self._connection.execute(statement)

        return [
            self._to_attempt(row)
            for row in result.mappings().all()
        ]

    async def get_running(
        self,
    ) -> list[ExecutionAttempt]:
        statement = (
            select(execution_attempts)
            .where(
                execution_attempts.c.status
                == AttemptStatus.RUNNING.value
            )
            .order_by(
                execution_attempts.c.started_at,
                execution_attempts.c.attempt_id,
            )
        )

        result = await self._connection.execute(statement)

        return [
            self._to_attempt(row)
            for row in result.mappings().all()
        ]

    async def next_attempt_no(self, job_id: str) -> int:
        statement = select(
            func.coalesce(
                func.max(execution_attempts.c.attempt_no),
                0,
            )
        ).where(execution_attempts.c.job_id == job_id)

        result = await self._connection.execute(statement)

        return result.scalar_one() + 1

    async def finish(
        self,
        attempt_id: str,
        status: AttemptStatus,
        *,
        error_code: str | None = None,
    ) -> ExecutionAttempt:
        if status == AttemptStatus.RUNNING:
            raise ValueError("Требуется конечный статус попытки")

        statement = (
            update(execution_attempts)
            .where(
                execution_attempts.c.attempt_id == attempt_id,
                execution_attempts.c.status
                == AttemptStatus.RUNNING.value,
            )
            .values(
                status=status.value,
                finished_at=datetime.now(UTC),
                error_code=error_code,
            )
            .returning(*execution_attempts.c)
        )

        result = await self._connection.execute(statement)
        row = result.mappings().one_or_none()

        if row is None:
            raise RuntimeError(
                "Попытка не найдена или уже завершена"
            )

        return self._to_attempt(row)
