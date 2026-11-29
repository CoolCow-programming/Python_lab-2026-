from __future__ import annotations

from ..domain.analysis import (
    AnalysisContext,
    AnalysisReport,
    Evidence,
    Finding,
    make_report,
)
from ..domain.models import Submission


def template_ranges(source_code: str, template: str) -> tuple[tuple[int, int], ...]:
    if not template.strip():
        return ()

    source_lines = source_code.splitlines()
    template_lines = template.splitlines()
    width = len(template_lines)

    return tuple(
         (index + 1, index + width
          ) for index in range(
              len(source_lines) - width + 1
              ) if source_lines[index:index + width] == template_lines
           )


class TemplateAnalyzer:
    analyzer_id = "template"
    analyzer_version = "1.0"

    def analyze(self, submission: Submission,
                context: AnalysisContext,) -> AnalysisReport:
        template = context.assignment.allowed_template
        ranges = template_ranges(submission.code, template)

        evidence = tuple(
            Evidence(
                submission_id=submission.submission_id,
                field="code",
                start_line=start,
                end_line=end,
            )
            for start, end in ranges
        )

        finding = Finding(
            kind="similarity",
            score=None,
            evidence=evidence,
            explanation=(
                "Найденны совпадения с разрешённым шаблоном: "
                f"{len(ranges)}."
                "Совпадение с разрешённым шаблоном допустимы."
                if ranges
                else "Совпадений не найденро."
            ),
        )

        return make_report(
            submission=submission,
            context=context,
            analyzer_id=self.analyzer_id,
            version=self.analyzer_version,
            findings=(finding,),
            review_required=False,
        )
