
from dataclasses import replace

from online_school.analyzers.cache import FeatureCache
from online_school.domain.models import Submission, AIDeclaration


def make_submission(code: str) -> Submission:
    return Submission(
        schema_version=1,
        submission_id="sub-1",
        student_id="student-1",
        assignment_id="task-1",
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


def test_cache_get():
    cache = FeatureCache()
    submission = make_submission("x = 25")

    result = cache.get(submission)

    assert result == {
        ("x", "=", "25"): ((1, 1),)
    }
    assert len(cache) == 1


def test_cache_reuse():
    cache = FeatureCache()
    submission = make_submission("x = 25")

    first = cache.get(submission)
    second = cache.get(submission)

    assert first is second
    assert len(cache) == 1


def test_cache_changed_submission():
    cache = FeatureCache()

    first = make_submission("x = 25")
    second = replace(first, code="x = 30")

    first_result = cache.get(first)
    second_result = cache.get(second)

    assert first_result != second_result
    assert len(cache) == 2


def test_cache_changed_template():
    cache = FeatureCache()

    submission = make_submission(
        "import math\nx = 25"
    )

    first = cache.get(submission)

    second = cache.get(
        submission,
        template="import math",
    )

    assert first != second
    assert len(cache) == 2

    assert second == {
        ("x", "=", "25"): ((2, 2),)
    }


def test_cache_clear():
    cache = FeatureCache()
    submission = make_submission("x = 25")

    cache.get(submission)

    assert len(cache) == 1

    cache.clear()

    assert len(cache) == 0
