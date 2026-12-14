from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from ...domain.analysis import AnalysisReport

from .mappers import report_from_dict, report_to_dict
from .models import analysis_jobs, analysis_reports


class PostgreSQLReportRepository:
    def __init__(self, connection: AsyncConnection) -> None:
        self._connection = connection

    async def add(
        self,
        job_id: str,
        report: AnalysisReport,
    ) -> None:
        statement = insert(analysis_reports).values(
            report_id=report.report_id,
            job_id=job_id,
            created_at=datetime.fromisoformat(
                report.created_at
            ),
            payload=report_to_dict(report),
        )

        await self._connection.execute(statement)

    async def get(
        self,
        report_id: str,
    ) -> AnalysisReport | None:
        statement = select(
            analysis_reports.c.payload
        ).where(
            analysis_reports.c.report_id == report_id
        )

        result = await self._connection.execute(statement)
        payload = result.scalar_one_or_none()

        if payload is None:
            return None

        return report_from_dict(payload)

    async def get_by_job_id(
        self,
        job_id: str,
    ) -> AnalysisReport | None:
        statement = select(
            analysis_reports.c.payload
        ).where(
            analysis_reports.c.job_id == job_id
        )

        result = await self._connection.execute(statement)
        payload = result.scalar_one_or_none()

        if payload is None:
            return None

        return report_from_dict(payload)

    async def get_by_submission_id(
        self,
        submission_id: str,
    ) -> tuple[AnalysisReport, ...]:
        statement = (
            select(analysis_reports.c.payload)
            .join(
                analysis_jobs,
                analysis_reports.c.job_id
                == analysis_jobs.c.job_id,
            )
            .where(
                analysis_jobs.c.submission_id
                == submission_id
            )
            .order_by(
                analysis_reports.c.created_at,
                analysis_reports.c.report_id,
            )
        )

        result = await self._connection.execute(statement)

        return tuple(
            report_from_dict(payload)
            for payload in result.scalars()
        )

    async def all(self) -> tuple[AnalysisReport, ...]:
        statement = select(
            analysis_reports.c.payload
        ).order_by(
            analysis_reports.c.created_at,
            analysis_reports.c.report_id,
        )

        result = await self._connection.execute(statement)

        return tuple(
            report_from_dict(payload)
            for payload in result.scalars()
        )

    async def count(self) -> int:
        statement = select(func.count()).select_from(
            analysis_reports
        )

        result = await self._connection.execute(statement)

        return result.scalar_one()