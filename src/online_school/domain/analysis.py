from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4
from .models import Assignment, Submission
from .hashing import stable_hash, submission_hash


@dataclass(frozen=True, slots=True)
class Evidence:
    submission_id: str
    field: Literal["text", "code"]
    start_line: int
    end_line: int


@dataclass(frozen=True, slots=True)
class Finding:
    kind: Literal["similaraty", "rubric_feedback", "processing_error"]
    score: float | None
    evidence: tuple[Evidence, ...]
    explanation: str


@dataclass(frozen=True, slots=True)
class AnalysisContext:
    assignment: Assignment


@dataclass(frozen=True, slots=True)
class AnalysisReport:
    report_id: str
    submission_id: str
    assignment_id: str
    submission_hash: str
    analyzer_id: str
    analyzer_version: str
    config_hash: str
    findings: tuple[Finding, ...]
    created_at: str
    review_requiered: bool


def analysis_config_hash(
    context: AnalysisContext,
    analyzer_id: str,
    version: str,
) -> str:
    return stable_hash(
        {
            "assignment_id": context.assignment.assignment_id,
            "analyzer_id": analyzer_id,
            "analyzer_version": version,
        }
    )


def make_report(
        submission: Submission,
        context: AnalysisContext,
        analyzer_id: str,
        version: str,
        findings: tuple[Finding, ...],
        review_required: bool = False
) -> AnalysisReport:
    config_hash = analysis_config_hash(
        context,
        analyzer_id,
        version,
    )
    return AnalysisReport(
        report_id=str(uuid4()),
        submission_id=submission.submission_id,
        assignment_id=context.assignment.assignment_id,
        submission_hash=submission_hash(submission),
        analyzer_id=analyzer_id,
        analyzer_version=version,
        config_hash=config_hash,
        findings=findings,
        created_at=datetime.now(timezone.utc).isoformat(),
        review_requiered=review_required,
    )
