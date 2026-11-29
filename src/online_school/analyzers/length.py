from __future__ import annotations
from ..domain.analysis import (
    AnalysisContext,
    AnalysisReport,
    Evidence,
    Finding,
    make_report
)
from ..domain.models import Submission


def nonempty_line_numbers(content: str) -> tuple[str, ...]:
    return tuple(
        number for number, line in enumerate(content.splitlines(), 1)
        if line.strip())


class LengthAnalyzer:
    analyzer_id = "length"
    analyzer_version = "1.0"

    def analyze(
            self, submission: Submission, context: AnalysisContext
            ) -> AnalysisReport:
        text_lines = nonempty_line_numbers(submission.text)
        code_lines = nonempty_line_numbers(submission.code)
        text_evidence = tuple(
            Evidence(
                submission_id=submission.submission_id,
                field="text",
                start_line=line_no,
                end_line=line_no,
            )
            for line_no in text_lines
        )
        code_evidence = tuple(
            Evidence(
                submission_id=submission.submission_id,
                field="code",
                start_line=line_no,
                end_line=line_no,
            )
            for line_no in code_lines
        )
        finding = Finding(
            kind="rubric_feedback", score=None,
            evidence=text_evidence + code_evidence,
            explanation=(f"Непустые строки: text={len(text_lines)}, "
                f"code={len(code_lines)}."
            ),)
        return make_report(
            submission=submission,
            context=context,
            analyzer_id=self.analyzer_id,
            version=self.analyzer_version,
            findings=(finding,),
        )
