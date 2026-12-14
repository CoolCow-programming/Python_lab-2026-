import json
from copy import deepcopy
from dataclasses import replace

import pytest

from online_school.adapters.db.mappers import (
    submission_to_dict,
    submission_from_dict,
    context_to_dict,
    context_from_dict,
    report_to_dict,
    report_from_dict,
)
from online_school.domain.models import AIDeclaration
from online_school.domain.analysis import (
    Evidence,
    Finding,
    make_report,
)


def json_roundtrip(data: dict) -> dict:
    return json.loads(
        json.dumps(data, ensure_ascii=False)
    )


@pytest.fixture
def report(valid_submission, analysis_content):
    evidence = Evidence(
        submission_id=valid_submission.submission_id,
        field="code",
        start_line=1,
        end_line=1,
    )

    finding = Finding(
        kind="rubric_feedback",
        score=0.8,
        evidence=(evidence,),
        explanation="Проверка выполнена",
    )

    return make_report(
        submission=valid_submission,
        context=analysis_content,
        analyzer_id="test-analyzer",
        version="1.0",
        findings=(finding,),
        review_required=True,
    )


# Submission


def test_submission_to_dict(valid_submission):
    data = submission_to_dict(valid_submission)

    assert isinstance(data, dict)
    assert data["submission_id"] == valid_submission.submission_id
    assert data["student_id"] == valid_submission.student_id
    assert data["assignment_id"] == valid_submission.assignment_id
    assert data["text"] == valid_submission.text
    assert data["code"] == valid_submission.code
    assert isinstance(data["ai_declaration"], dict)


def test_submission_roundtrip(valid_submission):
    data = json_roundtrip(
        submission_to_dict(valid_submission)
    )

    restored = submission_from_dict(data)

    assert restored == valid_submission
    assert isinstance(restored.ai_declaration, AIDeclaration)


@pytest.mark.parametrize("used", [True, False])
def test_submission_ai_declaration(valid_submission, used):
    declaration = AIDeclaration(
        used=used,
        tool="ChatGPT" if used else None,
        purpose="Проверка кода" if used else None,
        verified_by_student=True,
    )

    submission = replace(
        valid_submission,
        ai_declaration=declaration,
    )

    data = json_roundtrip(
        submission_to_dict(submission)
    )

    restored = submission_from_dict(data)

    assert restored == submission
    assert restored.ai_declaration == declaration


def test_submission_without_template(valid_submission):
    submission = replace(
        valid_submission,
        template_id=None,
    )

    restored = submission_from_dict(
        json_roundtrip(submission_to_dict(submission))
    )

    assert restored == submission
    assert restored.template_id is None


def test_submission_mapper_does_not_mutate_data(valid_submission):
    data = json_roundtrip(
        submission_to_dict(valid_submission)
    )
    original = deepcopy(data)

    submission_from_dict(data)

    assert data == original


# AnalysisContext


def test_context_to_dict(analysis_content):
    data = context_to_dict(analysis_content)

    assert isinstance(data, dict)
    assert isinstance(data["assignment"], dict)
    assert (
        data["assignment"]["assignment_id"]
        == analysis_content.assignment.assignment_id
    )


def test_context_roundtrip(analysis_content):
    data = json_roundtrip(
        context_to_dict(analysis_content)
    )

    restored = context_from_dict(data)

    assert restored == analysis_content
    assert isinstance(restored.assignment.requirements, tuple)


@pytest.mark.parametrize(
    "requirements",
    [
        (),
        ("Первое требование",),
        ("Первое требование", "Второе требование"),
    ],
)
def test_context_requirements(analysis_content, requirements):
    assignment = replace(
        analysis_content.assignment,
        requirements=requirements,
    )

    context = replace(
        analysis_content,
        assignment=assignment,
    )

    restored = context_from_dict(
        json_roundtrip(context_to_dict(context))
    )

    assert restored == context
    assert restored.assignment.requirements == requirements


def test_context_mapper_does_not_mutate_data(analysis_content):
    data = json_roundtrip(
        context_to_dict(analysis_content)
    )
    original = deepcopy(data)

    context_from_dict(data)

    assert data == original


# AnalysisReport


def test_report_to_dict(report):
    data = report_to_dict(report)

    assert isinstance(data, dict)
    assert data["report_id"] == report.report_id
    assert data["submission_id"] == report.submission_id
    assert data["submission_hash"] == report.submission_hash
    assert data["config_hash"] == report.config_hash
    assert isinstance(data["findings"][0], dict)
    assert isinstance(data["findings"][0]["evidence"][0], dict)


def test_report_roundtrip(report):
    data = json_roundtrip(
        report_to_dict(report)
    )

    restored = report_from_dict(data)

    assert restored == report
    assert isinstance(restored.findings, tuple)
    assert isinstance(restored.findings[0], Finding)
    assert isinstance(restored.findings[0].evidence, tuple)
    assert isinstance(restored.findings[0].evidence[0], Evidence)


def test_report_without_findings(report):
    report = replace(report, findings=())

    restored = report_from_dict(
        json_roundtrip(report_to_dict(report))
    )

    assert restored == report
    assert restored.findings == ()


@pytest.mark.parametrize("score", [None, 0.0, 0.5, 1.0])
def test_report_finding_score(report, score):
    finding = replace(
        report.findings[0],
        score=score,
    )

    report = replace(
        report,
        findings=(finding,),
    )

    restored = report_from_dict(
        json_roundtrip(report_to_dict(report))
    )

    assert restored == report
    assert restored.findings[0].score == score


def test_report_multiple_findings(report):
    first = report.findings[0]

    second = Finding(
        kind="processing_error",
        score=None,
        evidence=(),
        explanation="Ошибка обработки",
    )

    report = replace(
        report,
        findings=(first, second),
    )

    restored = report_from_dict(
        json_roundtrip(report_to_dict(report))
    )

    assert restored == report
    assert len(restored.findings) == 2


def test_report_multiple_evidence(report):
    first = report.findings[0].evidence[0]

    second = Evidence(
        submission_id=report.submission_id,
        field="text",
        start_line=2,
        end_line=3,
    )

    finding = replace(
        report.findings[0],
        evidence=(first, second),
    )

    report = replace(
        report,
        findings=(finding,),
    )

    restored = report_from_dict(
        json_roundtrip(report_to_dict(report))
    )

    assert restored == report
    assert len(restored.findings[0].evidence) == 2


def test_report_mapper_does_not_mutate_data(report):
    data = json_roundtrip(
        report_to_dict(report)
    )
    original = deepcopy(data)

    report_from_dict(data)

    assert data == original