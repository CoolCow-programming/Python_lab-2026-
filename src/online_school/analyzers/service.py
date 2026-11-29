from __future__ import annotations

from ..adapters.repository import SubmissionRepository
from ..domain.analysis import AnalysisContext, AnalysisReport
from ..domain.errors import AnalysisError
from .registry import AnalyzerRegistry


class AnalysisService:
    def __init__(
            self,
            repository: SubmissionRepository,
            registry: AnalyzerRegistry,
    ) -> None:
        self.repository = repository
        self.registry = registry

    def run(
            self,
            submission_id: str,
            analyzer_id: str,
            context: AnalysisContext,
    ) -> AnalysisReport:
        submission = self.repository.get(submission_id)

        if submission is None:
            raise AnalysisError(
                f"Решение не найдено: {submission_id}"
            )
        if submission.assignment_id != context.assignment.assignment_id:
            raise AnalysisError(
                "Контекст относится к другому заданию"
            )
        try:
            analyzer = self.registry.get(analyzer_id)
        except KeyError as exc:
            raise AnalysisError(
                f"Анализатор Не найден: {analyzer_id}"
            ) from exc
        try:
            report = analyzer.analyze(submission, context)
        except Exception as exc:
            raise AnalysisError(
                f"Ошибка выполнения анализатора: {analyzer_id}"
            ) from exc
        
        if (
            report.analyzer_id != analyzer.analyzer_id
            or report.analyzer_version != analyzer.analyzer_version
        ):
            raise AnalysisError(
                "Отчет не соответстывавет запущенному анализатору"
            )
        if report.submission_id != submission.submission_id:
            raise AnalysisError(
                "Отчёт относится к другой работе"
            )

        if report.assignment_id != context.assignment.assignment_id:
            raise AnalysisError(
                "Отчёт относится к другому заданию"
            )

        return report
