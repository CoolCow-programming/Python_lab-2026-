import pytest

from online_school.domain.decision import (
    DecisionOutcome,
    TeacherDecision,
)


@pytest.mark.parametrize("outcome", list(DecisionOutcome))
def test_create_teacher_decision(outcome):
    decision = TeacherDecision(
        report_id="report-1",
        teacher_id="teacher-1",
        outcome=outcome,
        rationale="Результат проверки преподавателем",
    )

    assert decision.decision_id
    assert decision.report_id == "report-1"
    assert decision.teacher_id == "teacher-1"
    assert decision.outcome == outcome
    assert decision.created_at.tzinfo is not None


def test_policy_violation_requires_rationale():
    with pytest.raises(ValueError):
        TeacherDecision(
            report_id="report-1",
            teacher_id="teacher-1",
            outcome=DecisionOutcome.POLICY_VIOLATION,
            rationale="   ",
        )


def test_no_issue_without_rationale():
    decision = TeacherDecision(
        report_id="report-1",
        teacher_id="teacher-1",
        outcome=DecisionOutcome.NO_ISSUE,
    )

    assert decision.rationale == ""


def test_invalid_outcome():
    with pytest.raises(ValueError):
        TeacherDecision(
            report_id="report-1",
            teacher_id="teacher-1",
            outcome="invalid",
        )