
import pytest

from online_school.analyzers.index import TokenIndex
from online_school.domain.models import (
    Submission,
    Assignment,
    AIDeclaration,
)


def make_submission(
    submission_id: str,
    student_id: str,
    code: str,
    assignment_id: str = "task-1",
) -> Submission:
    return Submission(
        schema_version=1,
        submission_id=submission_id,
        student_id=student_id,
        assignment_id=assignment_id,
        submitted_at="2026-01-01T12:00:00Z",
        text="",
        code=code,
        template_id=None,
        ai_declaration=AIDeclaration(
            used=False,
            tool=None,
            purpose=None,
            verified_by_student=True,
        ),
    )


@pytest.fixture
def index():
    return TokenIndex()


@pytest.fixture
def assignment():
    return Assignment(
        assignment_id="task-1",
        allowed_template="",
        requirements=(),
    )


def test_extract_tokens(index):
    result = index.extract_tokens("x = 10")

    assert result == frozenset({"x", "=", "10"})


def test_extract_tokens_ignores_comments(index):
    result = index.extract_tokens(
        "x = 10  # comment"
    )

    assert result == frozenset({"x", "=", "10"})


def test_extract_tokens_excludes_template(index):
    result = index.extract_tokens(
        "import math\nx = 10",
        template="import math",
    )

    assert result == frozenset({"x", "=", "10"})


def test_extract_tokens_empty(index):
    assert index.extract_tokens("") == frozenset()


def test_extract_tokens_unique(index):
    result = index.extract_tokens("x = x + x")

    assert result == frozenset({"x", "=", "+"})


def test_find_candidates(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    second = make_submission(
        "sub-2", "student-2", "x = 20"
    )

    third = make_submission(
        "sub-3", "student-3", "y = 10"
    )

    fourth = make_submission(
        "sub-4", "student-4", "print('hello')"
    )

    index.build(
        [first, second, third, fourth],
        assignment,
    )

    result = index.find_candidates(
        first, assignment
    )

    assert result == frozenset({"sub-2", "sub-3"})


def test_min_common_tokens(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    second = make_submission(
        "sub-2", "student-2", "x = 20"
    )

    third = make_submission(
        "sub-3", "student-3", "y = 30"
    )

    index.build(
        [first, second, third],
        assignment,
    )

    result = index.find_candidates(
        first,
        assignment,
        min_common_tokens=2,
    )

    assert result == frozenset({"sub-2"})


def test_index_excludes_self(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    index.build([first], assignment)

    result = index.find_candidates(
        first, assignment
    )

    assert result == frozenset()


def test_index_different_assignments(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    second = make_submission(
        "sub-2", "student-2", "x = 10",
        assignment_id="task-2",
    )

    index.build([first, second], assignment)

    result = index.find_candidates(
        first, assignment
    )

    assert result == frozenset()


def test_index_invalid_code(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    second = make_submission(
        "sub-2", "student-2", "x ="
    )

    index.build([first, second], assignment)

    assert index.find_candidates(
        first, assignment
    ) == frozenset()


def test_index_empty(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    index.build([], assignment)

    assert index.find_candidates(
        first, assignment
    ) == frozenset()


def test_index_invalid_minimum(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    with pytest.raises(ValueError):
        index.find_candidates(
            first,
            assignment,
            min_common_tokens=0,
        )


def test_index_rebuild(index, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 10"
    )

    second = make_submission(
        "sub-2", "student-2", "x = 20"
    )

    third = make_submission(
        "sub-3", "student-3", "x = 30"
    )

    index.build([first, second], assignment)

    assert index.find_candidates(
        first, assignment
    ) == frozenset({"sub-2"})

    index.build([first, third], assignment)

    assert index.find_candidates(
        first, assignment
    ) == frozenset({"sub-3"})
