import pytest
from online_school.analyzers.features import (
    tokenize_code,
    token_ngrams,
    exclude_template_tokens,
    extract_features,
    validate_code,
    extract_feature_ranges,
    InvalidCodeError,
)


def test_tokenize_code():
    tokens = tokenize_code("x = 2 + 3")

    assert tuple(token.value for token in tokens) == (
        "x", "=", "2", "+", "3"
    )


def test_tokenize_ignores_comments():
    tokens = tokenize_code("x = 1  # comment")

    assert tuple(token.value for token in tokens) == (
        "x", "=", "1"
    )


def test_tokenize_empty_code():
    assert tokenize_code("") == ()


def test_tokenize_line_numbers():
    tokens = tokenize_code("# comment\nx = 1\nprint(x)")

    assert tokens[0].start_line == 2
    assert tokens[-1].end_line == 3


def test_tokenize_formatting():
    first = tokenize_code("x=1+2")
    second = tokenize_code("x = 1 + 2")

    assert tuple(token.value for token in first) == tuple(
        token.value for token in second
    )


def test_token_ngrams():
    tokens = tokenize_code("x = 2 + 3")

    assert token_ngrams(tokens) == frozenset({
        ("x", "=", "2"),
        ("=", "2", "+"),
        ("2", "+", "3"),
    })


def test_token_ngrams_empty():
    assert token_ngrams(()) == frozenset()


def test_token_ngrams_short_code():
    tokens = tokenize_code("x +")

    assert token_ngrams(tokens) == frozenset()


def test_token_ngrams_duplicates():
    tokens = tokenize_code("x + x + x")

    assert token_ngrams(tokens) == frozenset({
        ("x", "+", "x"),
        ("+", "x", "+"),
    })


def test_token_ngrams_invalid_size():
    tokens = tokenize_code("x = 1")

    with pytest.raises(ValueError):
        token_ngrams(tokens, n=0)


def test_exclude_template_tokens():
    tokens = tokenize_code("import math\nx = 25")

    filtered = exclude_template_tokens(tokens, ((1, 1),))

    assert tuple(token.value for token in filtered) == (
        "x", "=", "25"
    )


def test_exclude_template_preserves_line_numbers():
    tokens = tokenize_code("import math\nx = 25")

    filtered = exclude_template_tokens(tokens, ((1, 1),))

    assert filtered[0].start_line == 2


def test_extract_features_with_template():
    code = "import math\nx = 25"

    assert extract_features(code, "import math") == frozenset({
        ("x", "=", "25"),
    })


def test_extract_features_only_template():
    code = "print('Hello world')"

    assert extract_features(code, code) == frozenset()


def test_extract_features_without_template():
    code = "x = 1 + 2"

    assert extract_features(code) == token_ngrams(
        tokenize_code(code)
    )


def test_validate_correct_code():
    assert validate_code("x = 1") is None


def test_extract_features_invalid_syntax():
    with pytest.raises(InvalidCodeError):
        extract_features("x =")


def test_extract_features_unclosed_bracket():
    with pytest.raises(InvalidCodeError):
        extract_features("print(")


def test_extract_features_empty_code():
    assert extract_features("") == frozenset()


def test_extract_features_only_comments():
    code = "# first comment\n# second comment"

    assert extract_features(code) == frozenset()


def test_extract_feature_ranges():
    result = extract_feature_ranges("x = 25")

    assert result == {
        ("x", "=", "25"): ((1, 1),),
    }


def test_extract_feature_ranges_multiline():
    result = extract_feature_ranges("x = 25\ny = 10")

    assert result[("=", "25", "y")] == ((1, 2),)


def test_extract_feature_ranges_repeated():
    result = extract_feature_ranges("x = 1\nx = 1")

    assert result[("x", "=", "1")] == (
        (1, 1),
        (2, 2),
    )


def test_extract_feature_ranges_template():
    result = extract_feature_ranges(
        "import math\nx = 25",
        "import math",
    )

    assert result == {
        ("x", "=", "25"): ((2, 2),),
    }


def test_extract_feature_ranges_empty():
    assert extract_feature_ranges("") == {}
