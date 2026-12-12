
from dataclasses import replace

import pytest

from online_school.analyzers.index import TokenIndex
from online_school.domain.models import Assignment


@pytest.fixture
def make_submission(valid_submission):
    def factory(number, code="x = 10", assignment_id="task-1"):
        return replace(
            valid_submission,
            submission_id=f"sub-{number}",
            student_id=f"student-{number}",
            assignment_id=assignment_id,
            text="",
            code=code,
            template_id=None,
        )

    return factory


@pytest.fixture
def first(make_submission):
    return make_submission(1)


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


@pytest.mark.parametrize(
    "code, template, expected",
    [
        ("x = 10", "", {"x", "=", "10"}),
        ("x = 10  # comment", "", {"x", "=", "10"}),
        ("import math\nx = 10", "import math", {"x", "=", "10"}),
        ("", "", set()),
        ("x = x + x", "", {"x", "=", "+"}),
    ],
    ids=["normal", "comments", "template", "empty", "unique"],
)
def test_extract_tokens(index, code, template, expected):
    result = index.extract_tokens(code, template)

    assert result == frozenset(expected)


def test_find_candidates(index, assignment, first, make_submission):
    submissions = [
        first,
        make_submission(2, "x = 20"),
        make_submission(3, "y = 10"),
        make_submission(4, "print('hello')"),
    ]

    index.build(submissions, assignment)

    assert index.find_candidates(first, assignment) == frozenset({
        "sub-2", "sub-3",
    })


def test_min_common_tokens(index, assignment, first, make_submission):
    submissions = [
        first,
        make_submission(2, "x = 20"),
        make_submission(3, "y = 30"),
    ]

    index.build(submissions, assignment)

    assert index.find_candidates(
        first, assignment, min_common_tokens=2,
    ) == frozenset({"sub-2"})


@pytest.mark.parametrize(
    "include_first, candidates",
    [
        (True, []),
        (True, [("x = 10", "task-2")]),
        (True, [("x =", "task-1")]),
        (False, []),
    ],
    ids=["self", "different_assignments", "invalid_code", "empty"],
)
def test_index_no_candidates(
    index, assignment, first, make_submission,
    include_first, candidates,
):
    submissions = [first] if include_first else []

    submissions.extend(
        make_submission(number, code, assignment_id)
        for number, (code, assignment_id) in enumerate(candidates, start=2)
    )

    index.build(submissions, assignment)

    assert index.find_candidates(first, assignment) == frozenset()


def test_index_invalid_minimum(index, assignment, first):
    with pytest.raises(ValueError):
        index.find_candidates(
            first, assignment, min_common_tokens=0,
        )


def test_index_rebuild(index, assignment, first, make_submission):
    second = make_submission(2, "x = 20")
    third = make_submission(3, "x = 30")

    index.build([first, second], assignment)
    assert index.find_candidates(first, assignment) == frozenset({"sub-2"})

    index.build([first, third], assignment)
    assert index.find_candidates(first, assignment) == frozenset({"sub-3"})
