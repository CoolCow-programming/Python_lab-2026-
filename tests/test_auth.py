import json
from types import SimpleNamespace

import pytest

from online_school.adapters.auth import TokenAuthAdapter
from online_school.domain.principal import Principal, Role


@pytest.fixture
def submission():
    return SimpleNamespace(
        student_id="student-1",
        assignment_id="assignment-1",
    )


@pytest.fixture
def student():
    return Principal(
        user_id="student-1",
        role=Role.STUDENT,
    )


@pytest.fixture
def teacher():
    return Principal(
        user_id="teacher-1",
        role=Role.TEACHER,
        assignment_ids=frozenset({"assignment-1"}),
    )


def test_student_can_access_own_submission(student, submission):
    assert student.can_access(submission)


def test_student_cannot_access_other_submission(student, submission):
    submission.student_id = "student-2"

    assert not student.can_access(submission)


def test_student_can_submit_own_work(student, submission):
    assert student.can_submit(submission)


def test_student_cannot_submit_other_work(student, submission):
    submission.student_id = "student-2"

    assert not student.can_submit(submission)


def test_teacher_can_access_assigned_work(teacher, submission):
    assert teacher.can_access(submission)


def test_teacher_cannot_access_other_assignment(teacher, submission):
    submission.assignment_id = "assignment-2"

    assert not teacher.can_access(submission)


def test_teacher_cannot_submit_work(teacher, submission):
    assert not teacher.can_submit(submission)


def test_valid_student_token(student):
    adapter = TokenAuthAdapter({"student-token": student})

    assert adapter.authenticate("student-token") == student


def test_valid_teacher_token(teacher):
    adapter = TokenAuthAdapter({"teacher-token": teacher})

    assert adapter.authenticate("teacher-token") == teacher


@pytest.mark.parametrize("token", ["", "unknown", "invalid"])
def test_invalid_token(student, token):
    adapter = TokenAuthAdapter({"student-token": student})

    assert adapter.authenticate(token) is None


def test_auth_from_env(monkeypatch):
    tokens = {
        "student-token": {
            "user_id": "student-1",
            "role": "student",
        },
        "teacher-token": {
            "user_id": "teacher-1",
            "role": "teacher",
            "assignment_ids": ["assignment-1"],
        },
    }

    monkeypatch.setenv("AUTH_TOKENS", json.dumps(tokens))

    adapter = TokenAuthAdapter.from_env()

    student = adapter.authenticate("student-token")
    teacher = adapter.authenticate("teacher-token")

    assert student.user_id == "student-1"
    assert student.role == Role.STUDENT

    assert teacher.user_id == "teacher-1"
    assert teacher.role == Role.TEACHER
    assert teacher.assignment_ids == frozenset({"assignment-1"})


@pytest.mark.parametrize(
    "config",
    [
        "",
        "{}",
        "[]",
        "invalid-json",
        '{"token": {"user_id": "user-1", "role": "admin"}}',
    ],
)
def test_invalid_auth_config(monkeypatch, config):
    monkeypatch.setenv("AUTH_TOKENS", config)

    with pytest.raises((ValueError, RuntimeError)):
        TokenAuthAdapter.from_env()