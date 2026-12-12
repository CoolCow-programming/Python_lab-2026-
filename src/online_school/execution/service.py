
from typing import Mapping
from uuid import uuid4

from ..adapters.repository import SubmissionRepository
from ..analyzers.protocol import AsyncAnalyzer
from ..domain.analysis import (
    AnalysisContext,
    AnalysisReport,
    analysis_config_hash,
)
from ..domain.hashing import submission_hash
from ..domain.job import AnalysisJob
from ..domain.models import Assignment
from .executor import JobExecutor, JobRequest


class AnalysisJobService:
    def __init__(
        self,
        repository: SubmissionRepository,
        executor: JobExecutor,
        assignments: Mapping[str, Assignment],
        analyzers: Mapping[str, AsyncAnalyzer],
    ) -> None:
        self._repository = repository
        self._executor = executor
        self._assignments = dict(assignments)
        self._analyzers = dict(analyzers)

    def submit_analysis(
        self,
        submission_id: str,
        analyzer_id: str,
    ) -> AnalysisJob:
        submission = self._repository.get(submission_id)

        if submission is None:
            raise KeyError(
                f"Сдача не найдена: {submission_id}"
            )

        assignment = self._assignments.get(
            submission.assignment_id
        )

        if assignment is None:
            raise KeyError(
                f"Работа не найдена: {submission.assignment_id}"
            )

        analyzer = self._analyzers.get(analyzer_id)

        if analyzer is None:
            raise KeyError(
                f"Анализатор не найден: {analyzer_id}"
            )

        context = AnalysisContext(
            assignment=assignment,
        )

        job = AnalysisJob(
            job_id=str(uuid4()),
            submission_id=submission.submission_id,
            submission_hash=submission_hash(submission),
            analyzer_id=analyzer.analyzer_id,
            config_hash=analysis_config_hash(
                context,
                analyzer.analyzer_id,
                analyzer.analyzer_version,
            ),
        )

        request = JobRequest(
            job=job,
            submission=submission,
            context=context,
            analyzer=analyzer,
        )

        return self._executor.submit(request)

    def get_job(
        self,
        job_id: str,
    ) -> AnalysisJob | None:
        return self._executor.get_job(job_id)

    def get_report(
        self,
        job_id: str,
    ) -> AnalysisReport | None:
        return self._executor.get_report(job_id)

    def get_error(
        self,
        job_id: str,
    ) -> str | None:
        return self._executor.get_error(job_id)

    def cancel(
        self,
        job_id: str,
    ) -> bool:
        return self._executor.cancel(job_id)
