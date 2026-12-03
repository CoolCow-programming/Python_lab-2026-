
from online_school.analyzers.features import (
    tokenize_code,
    token_ngrams,
)
from online_school.analyzers.similarity import jaccard_similarity


def test_jaccard_identical():
    features = token_ngrams(tokenize_code("x = 1"))

    assert jaccard_similarity(features, features) == 1.0


def test_jaccard_different():
    first = token_ngrams(tokenize_code("x = 1"))
    second = token_ngrams(tokenize_code("y = 2"))

    assert jaccard_similarity(first, second) == 0.0


def test_jaccard_partial():
    first = token_ngrams(tokenize_code("x = 1 + 2"))
    second = token_ngrams(tokenize_code("x = 1 + 3"))

    assert jaccard_similarity(first, second) == 0.5


def test_jaccard_empty():
    assert jaccard_similarity(
        frozenset(),
        frozenset(),
    ) is None


def test_jaccard_one_empty():
    features = token_ngrams(tokenize_code("x = 1"))

    assert jaccard_similarity(
        features,
        frozenset(),
    ) == 0.0


def test_jaccard_symmetric():
    first = token_ngrams(tokenize_code("x = 1 + 2"))
    second = token_ngrams(tokenize_code("x = 1 + 3"))

    assert jaccard_similarity(first, second) == (
        jaccard_similarity(second, first)
    )
