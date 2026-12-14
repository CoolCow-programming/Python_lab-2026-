from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from ...domain.errors import ErrorCode, SubmissionError
from ...domain.hashing import submission_hash
from ...domain.models import Submission

from .mappers import submission_from_dict, submission_to_dict
from .models import submissions


class PostgreSQLSubmissionRepository:
    def __init__(self, connection: AsyncConnection) -> None:
        self._connection = connection

    async def add(self, submission: Submission) -> None:
        statement = (
            insert(submissions)
            .values(
                submission_id=submission.submission_id,
                student_id=submission.student_id,
                assignment_id=submission.assignment_id,
                submission_hash=submission_hash(submission),
                payload=submission_to_dict(submission),
            )
            .on_conflict_do_nothing(
                index_elements=[submissions.c.submission_id]
            )
            .returning(submissions.c.submission_id)
        )

        result = await self._connection.execute(statement)

        if result.scalar_one_or_none() is None:
            raise SubmissionError(
                ErrorCode.CONFLICT,
                "submission_id",
                "Id уже добавлен",
            )

    async def get(
        self,
        submission_id: str,
    ) -> Submission | None:
        statement = select(submissions.c.payload).where(
            submissions.c.submission_id == submission_id
        )

        result = await self._connection.execute(statement)
        payload = result.scalar_one_or_none()

        if payload is None:
            return None

        return submission_from_dict(payload)

    async def all(self) -> tuple[Submission, ...]:
        statement = select(submissions.c.payload).order_by(
            submissions.c.submission_id
        )

        result = await self._connection.execute(statement)

        return tuple(
            submission_from_dict(payload)
            for payload in result.scalars()
        )

    async def count(self) -> int:
        statement = select(func.count()).select_from(
            submissions
        )

        result = await self._connection.execute(statement)

        return result.scalar_one()