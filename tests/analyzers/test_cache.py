
from dataclasses import replace

import pytest

from online_school.analyzers.cache import FeatureCache


@pytest.fixture
def cache():
    return FeatureCache()


@pytest.fixture
def submission(valid_submission):
    return replace(
        valid_submission,
        text="",
        code="x = 25",
        template_id=None,
    )


def test_cache_get(cache, submission):
    assert cache.get(submission) == {
        ("x", "=", "25"): ((1, 1),)
    }
    assert len(cache) == 1


def test_cache_reuse(cache, submission):
    first = cache.get(submission)

    assert cache.get(submission) is first
    assert len(cache) == 1


@pytest.mark.parametrize(
    "code,changed_code,template,expected",
    [
        (
            "x = 25",
            "x = 30",
            "",
            {("x", "=", "30"): ((1, 1),)},
        ),
        (
            "import math\nx = 25",
            "import math\nx = 25",
            "import math",
            {("x", "=", "25"): ((2, 2),)},
        ),
    ],
    ids=["changed_submission", "changed_template"],
)
def test_cache_changed_key(
    cache, submission, code, changed_code, template, expected,
):
    first = cache.get(replace(submission, code=code))

    second = cache.get(
        replace(submission, code=changed_code),
        template=template,
    )

    assert first != second
    assert second == expected
    assert len(cache) == 2


def test_cache_clear(cache, submission):
    cache.get(submission)
    assert len(cache) == 1

    cache.clear()
    assert len(cache) == 0
