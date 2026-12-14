from dataclasses import asdict

from ...domain.models import (
    AIDeclaration,
    Assignment,
    Submission,
)
from ...domain.analysis import (
    AnalysisContext,
    AnalysisReport,
    Evidence,
    Finding,
)


def submission_to_dict(submission: Submission) -> dict:
    return asdict(submission)


def submission_from_dict(data: dict) -> Submission:
    values = data.copy()

    values["ai_declaration"] = AIDeclaration(
        **values["ai_declaration"]
    )

    return Submission(**values)


def context_to_dict(context: AnalysisContext) -> dict:
    return asdict(context)


def context_from_dict(data: dict) -> AnalysisContext:
    assignment = data["assignment"].copy()

    assignment["requirements"] = tuple(
        assignment["requirements"]
    )

    return AnalysisContext(
        assignment=Assignment(**assignment)
    )


def report_to_dict(report: AnalysisReport) -> dict:
    return asdict(report)


def report_from_dict(data: dict) -> AnalysisReport:
    values = data.copy()

    findings = []

    for finding_data in values["findings"]:
        finding = finding_data.copy()

        finding["evidence"] = tuple(
            Evidence(**evidence)
            for evidence in finding["evidence"]
        )

        findings.append(Finding(**finding))

    values["findings"] = tuple(findings)

    return AnalysisReport(**values)