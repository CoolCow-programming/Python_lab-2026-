
import pytest

from online_school.analyzers.features import (
    tokenize_code,
    token_ngrams,
)
from online_school.analyzers.similarity import jaccard_similarity


@pytest.mark.parametrize(
    "first,second,expected",
    [
        ("x = 1", "x = 1", 1.0),
        ("x = 1", "y = 2", 0.0),
        ("x = 1 + 2", "x = 1 + 3", 0.5),
        ("", "", None),
        ("x = 1", "", 0.0),
    ],
    ids=[
        "identical",
        "different",
        "partial",
        "empty",
        "one_empty",
    ],
)
def test_jaccard_similarity(first, second, expected):
    first = token_ngrams(tokenize_code(first))
    second = token_ngrams(tokenize_code(second))

    assert jaccard_similarity(first, second) == expected


def test_jaccard_symmetric():
    first = token_ngrams(tokenize_code("x = 1 + 2"))
    second = token_ngrams(tokenize_code("x = 1 + 3"))

    assert jaccard_similarity(first, second) == (
        jaccard_similarity(second, first)
    )
