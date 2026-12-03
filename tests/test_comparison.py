
import pytest

from online_school.domain.models import (
    Submission,
    Assignment,
    AIDeclaration,
)
from online_school.analyzers.comparison import ComprasionService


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
def assignment():
    return Assignment(
        assignment_id="task-1",
        allowed_template="",
        requirements=(),
    )


@pytest.fixture
def service():
    return ComprasionService()


def test_compare_identical(service, assignment):
    first = make_submission("sub-1", "student-1", "x = 1")
    second = make_submission("sub-2", "student-2", "x = 1")

    result = service.compare(first, second, assignment)

    assert result.score == 1.0
    assert result.status == "ok"
    assert result.intersection_size == 1
    assert result.union_size == 1


def test_compare_different(service, assignment):
    first = make_submission("sub-1", "student-1", "x = 1")
    second = make_submission("sub-2", "student-2", "y = 2")

    result = service.compare(first, second, assignment)

    assert result.score == 0.0
    assert result.status == "ok"


def test_compare_empty(service, assignment):
    first = make_submission("sub-1", "student-1", "")
    second = make_submission("sub-2", "student-2", "")

    result = service.compare(first, second, assignment)

    assert result.score is None
    assert result.status == "insufficient_data"


def test_compare_invalid_code(service, assignment):
    first = make_submission("sub-1", "student-1", "x =")
    second = make_submission("sub-2", "student-2", "x = 1")

    result = service.compare(first, second, assignment)

    assert result.score is None
    assert result.status == "invalid_code"


def test_compare_self(service, assignment):
    first = make_submission("sub-1", "student-1", "x = 1")

    with pytest.raises(ValueError):
        service.compare(first, first, assignment)


def test_compare_same_student(service, assignment):
    first = make_submission("sub-1", "student-1", "x = 1")
    second = make_submission("sub-2", "student-1", "x = 2")

    with pytest.raises(ValueError):
        service.compare(first, second, assignment)


def test_compare_different_assignments(service, assignment):
    first = make_submission("sub-1", "student-1", "x = 1")
    second = make_submission(
        "sub-2", "student-2", "x = 1", "task-2"
    )

    with pytest.raises(ValueError):
        service.compare(first, second, assignment)


def test_compare_wrong_assignment(service):
    first = make_submission("sub-1", "student-1", "x = 1")
    second = make_submission("sub-2", "student-2", "x = 1")

    assignment = Assignment(
        assignment_id="task-2",
        allowed_template="",
        requirements=(),
    )

    with pytest.raises(ValueError):
        service.compare(first, second, assignment)


def test_compare_only_template(service):
    code = "import math\nprint(math.pi)"

    first = make_submission("sub-1", "student-1", code)
    second = make_submission("sub-2", "student-2", code)

    assignment = Assignment(
        assignment_id="task-1",
        allowed_template=code,
        requirements=(),
    )

    result = service.compare(first, second, assignment)

    assert result.score is None
    assert result.status == "insufficient_data"


def test_compare_evidence(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 25"
    )

    second = make_submission(
        "sub-2", "student-2", "\nx = 25"
    )

    result = service.compare(first, second, assignment)

    assert len(result.evidence) == 2

    assert result.evidence[0].submission_id == "sub-1"
    assert result.evidence[0].field == "code"
    assert result.evidence[0].start_line == 1
    assert result.evidence[0].end_line == 1

    assert result.evidence[1].submission_id == "sub-2"
    assert result.evidence[1].field == "code"
    assert result.evidence[1].start_line == 2
    assert result.evidence[1].end_line == 2


def test_compare_no_evidence(service, assignment):
    first = make_submission("sub-1", "student-1", "x = 1")
    second = make_submission("sub-2", "student-2", "y = 2")

    result = service.compare(first, second, assignment)

    assert result.evidence == ()


def test_compare_template_evidence(service):
    first = make_submission(
        "sub-1", "student-1", "import math\nx = 25"
    )

    second = make_submission(
        "sub-2", "student-2", "import math\nx = 25"
    )

    assignment = Assignment(
        assignment_id="task-1",
        allowed_template="import math",
        requirements=(),
    )

    result = service.compare(first, second, assignment)

    assert result.score == 1.0
    assert len(result.evidence) == 2

    for evidence in result.evidence:
        assert evidence.start_line == 2
        assert evidence.end_line == 2


def test_compare_evidence_no_duplicates(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 1 + 2"
    )

    second = make_submission(
        "sub-2", "student-2", "x = 1 + 2"
    )

    result = service.compare(first, second, assignment)

    assert result.intersection_size == 3
    assert len(result.evidence) == 2


def test_compare_template_ranges(service):
    first = make_submission(
        "sub-1", "student-1", "import math\nx = 25"
    )

    second = make_submission(
        "sub-2", "student-2", "\nimport math\nx = 25"
    )

    assignment = Assignment(
        assignment_id="task-1",
        allowed_template="import math",
        requirements=(),
    )

    result = service.compare(first, second, assignment)

    assert len(result.template_evidence) == 2

    assert result.template_evidence[0].submission_id == "sub-1"
    assert result.template_evidence[0].start_line == 1
    assert result.template_evidence[0].end_line == 1

    assert result.template_evidence[1].submission_id == "sub-2"
    assert result.template_evidence[1].start_line == 2
    assert result.template_evidence[1].end_line == 2


def test_compare_without_template_evidence(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 25"
    )

    second = make_submission(
        "sub-2", "student-2", "x = 25"
    )

    result = service.compare(first, second, assignment)

    assert result.template_evidence == ()
    assert result.score == 1.0


def test_compare_only_template_evidence(service):
    first = make_submission(
        "sub-1", "student-1", "import math"
    )

    second = make_submission(
        "sub-2", "student-2", "import math"
    )

    assignment = Assignment(
        assignment_id="task-1",
        allowed_template="import math",
        requirements=(),
    )

    result = service.compare(first, second, assignment)

    assert result.score is None
    assert result.status == "insufficient_data"
    assert result.evidence == ()
    assert len(result.template_evidence) == 2


def test_top_k(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 1 + 2"
    )

    candidates = [
        make_submission(
            "sub-2", "student-2", "y = 10"
        ),
        make_submission(
            "sub-3", "student-3", "x = 1 + 3"
        ),
        make_submission(
            "sub-4", "student-4", "x = 1 + 2"
        ),
    ]

    results = service.top_k(
        first,
        candidates,
        assignment,
        k=2,
    )

    assert len(results) == 2

    assert results[0].second_submission_id == "sub-4"
    assert results[0].score == 1.0

    assert results[1].second_submission_id == "sub-3"
    assert results[1].score == 0.5


def test_top_k_filters_candidates(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 1"
    )

    candidates = [
        first,
        make_submission(
            "sub-2", "student-1", "x = 1"
        ),
        make_submission(
            "sub-3", "student-3", "x = 1", "task-2"
        ),
        make_submission(
            "sub-4", "student-4", "x = 1"
        ),
    ]

    results = service.top_k(
        first,
        candidates,
        assignment,
    )

    assert len(results) == 1
    assert results[0].second_submission_id == "sub-4"


def test_top_k_empty_candidates(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 1"
    )

    results = service.top_k(
        first,
        [],
        assignment,
    )

    assert results == ()


def test_top_k_invalid_code(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 1"
    )

    candidates = [
        make_submission(
            "sub-2", "student-2", "x ="
        ),
    ]

    results = service.top_k(
        first,
        candidates,
        assignment,
    )

    assert results == ()


def test_top_k_invalid_k(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 1"
    )

    with pytest.raises(ValueError):
        service.top_k(
            first,
            [],
            assignment,
            k=0,
        )


def test_top_k_equal_scores(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 1"
    )

    candidates = [
        make_submission(
            "sub-3", "student-3", "x = 1"
        ),
        make_submission(
            "sub-2", "student-2", "x = 1"
        ),
    ]

    results = service.top_k(
        first,
        candidates,
        assignment,
    )

    assert results[0].second_submission_id == "sub-2"
    assert results[1].second_submission_id == "sub-3"


def test_compare_uses_cache(service, assignment):
    first = make_submission(
        "sub-1", "student-1", "x = 25"
    )

    second = make_submission(
        "sub-2", "student-2", "x = 25"
    )

    assert len(service._cache) == 0

    first_result = service.compare(
        first, second, assignment
    )

    assert len(service._cache) == 2

    second_result = service.compare(
        first, second, assignment
    )

    assert len(service._cache) == 2
    assert first_result == second_result


def test_compare_renamed_variables(service, assignment):
    first = make_submission(
        "sub-1",
        "student-1",
        "x = 1 + 2",
    )

    second = make_submission(
        "sub-2",
        "student-2",
        "y = 1 + 2",
    )

    result = service.compare(
        first, second, assignment
    )

    assert result.status == "ok"
    assert result.score == 0.5
    assert result.intersection_size == 2
    assert result.union_size == 4


def test_top_k_repeated_versions(service, assignment):
    first = make_submission(
        "sub-1",
        "student-1",
        "x = 1 + 2",
    )

    candidates = [
        first,
        make_submission(
            "sub-2",
            "student-1",
            "x = 1 + 2",
        ),
        make_submission(
            "sub-3",
            "student-1",
            "x = 1 + 3",
        ),
        make_submission(
            "sub-4",
            "student-2",
            "x = 1 + 2",
        ),
    ]

    results = service.top_k(
        first,
        candidates,
        assignment,
        k=5,
    )

    assert len(results) == 1
    assert results[0].second_submission_id == "sub-4"
    assert results[0].score == 1.0
