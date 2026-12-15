from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from ...domain.decision import DecisionOutcome, TeacherDecision
from .models import teacher_decisions


class PostgreSQLTeacherDecisionRepository:
    def __init__(self, connection: AsyncConnection) -> None:
        self._connection = connection

    @staticmethod
    def _to_decision(row) -> TeacherDecision:
        return TeacherDecision(
            decision_id=row["decision_id"],
            report_id=row["report_id"],
            teacher_id=row["teacher_id"],
            outcome=DecisionOutcome(row["outcome"]),
            rationale=row["rationale"],
            created_at=row["created_at"],
        )

    async def add(self, decision: TeacherDecision) -> None:
        statement = insert(teacher_decisions).values(
            decision_id=decision.decision_id,
            report_id=decision.report_id,
            teacher_id=decision.teacher_id,
            outcome=decision.outcome.value,
            rationale=decision.rationale,
            created_at=decision.created_at,
        )

        await self._connection.execute(statement)

    async def get(
        self,
        decision_id: str,
    ) -> TeacherDecision | None:
        statement = select(teacher_decisions).where(
            teacher_decisions.c.decision_id == decision_id
        )

        result = await self._connection.execute(statement)
        row = result.mappings().one_or_none()

        if row is None:
            return None

        return self._to_decision(row)

    async def get_by_report_id(
        self,
        report_id: str,
    ) -> list[TeacherDecision]:
        statement = (
            select(teacher_decisions)
            .where(
                teacher_decisions.c.report_id == report_id
            )
            .order_by(
                teacher_decisions.c.created_at,
                teacher_decisions.c.decision_id,
            )
        )

        result = await self._connection.execute(statement)

        return [
            self._to_decision(row)
            for row in result.mappings().all()
        ]