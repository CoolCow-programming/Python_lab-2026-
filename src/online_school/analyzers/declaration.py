from __future__ import annotations

from ..domain.analysis import (
    AnalysisContext, AnalysisReport,
    Finding, make_report,
)
from ..domain.models import Submission


class DeclarationAnalyzer:
    analyzer_id = "declaration"
    analyzer_version = "1.0"

    def analyze(
            self,
            submission: Submission,
            context: AnalysisContext,
    ) -> AnalysisReport:
        declaration = submission.ai_declaration
        issues: list[str] = []

        if declaration.used:
            explanation = (
                f"Пользователь указал использование AI "
                f"Инструмент: {declaration.tool}."
                f"Назначение {declaration.purpose}."
            )
            if not declaration.tool or not declaration.tool.strip():
                issues.append("Не указан инстурмент AI.")
            if not declaration.purpose or not declaration.purpose.strip():
                issues.append("Не указана цель использования AI")

        else:
            explanation = "Студент указал, что AI не использовался."

        if not declaration.verified_by_student:
            issues.append(
                "Студент не подтвердил проверку результата"
            )
        if issues:
            explanation += " " +  " ".join(issues)

        finding = Finding(
            kind="rubric_feedback",
            score=None,
            evidence=(),
            explanation=explanation,
        )

        return make_report(
            submission=submission,
            context=context,
            analyzer_id=self.analyzer_id,
            version=self.analyzer_version,
            findings=(finding,),
            review_required=bool(issues)
        )
