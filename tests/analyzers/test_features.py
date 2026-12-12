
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


@pytest.mark.parametrize("code,expected", [
    ("x = 2 + 3", ("x", "=", "2", "+", "3")),
    ("x = 1  # comment", ("x", "=", "1")),
    ("", ()),
], ids=["normal", "comments", "empty"])
def test_tokenize_code(code, expected):
    assert tuple(token.value for token in tokenize_code(code)) == expected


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


@pytest.mark.parametrize("code,expected", [
    ("x = 2 + 3", {
        ("x", "=", "2"),
        ("=", "2", "+"),
        ("2", "+", "3"),
    }),
    ("", set()),
    ("x +", set()),
    ("x + x + x", {
        ("x", "+", "x"),
        ("+", "x", "+"),
    }),
], ids=["normal", "empty", "short", "duplicates"])
def test_token_ngrams(code, expected):
    result = token_ngrams(tokenize_code(code))

    assert isinstance(result, frozenset)
    assert result == frozenset(expected)


def test_token_ngrams_invalid_size():
    with pytest.raises(ValueError):
        token_ngrams(tokenize_code("x = 1"), n=0)


def test_exclude_template_tokens():
    tokens = tokenize_code("import math\nx = 25")
    filtered = exclude_template_tokens(tokens, ((1, 1),))

    assert tuple(token.value for token in filtered) == ("x", "=", "25")
    assert filtered[0].start_line == 2


@pytest.mark.parametrize("code,template,expected", [
    ("import math\nx = 25", "import math", {("x", "=", "25")}),
    ("print('Hello world')", "print('Hello world')", set()),
    ("", "", set()),
    ("# first comment\n# second comment", "", set()),
], ids=["template", "only_template", "empty", "comments"])
def test_extract_features(code, template, expected):
    result = extract_features(code, template)

    assert isinstance(result, frozenset)
    assert result == frozenset(expected)


def test_extract_features_without_template():
    code = "x = 1 + 2"

    assert extract_features(code) == token_ngrams(tokenize_code(code))


def test_validate_correct_code():
    assert validate_code("x = 1") is None


@pytest.mark.parametrize("code", [
    "x =",
    "print(",
], ids=["invalid_syntax", "unclosed_bracket"])
def test_extract_features_invalid_code(code):
    with pytest.raises(InvalidCodeError):
        extract_features(code)


@pytest.mark.parametrize("code,template,expected", [
    ("x = 25", "", {
        ("x", "=", "25"): ((1, 1),),
    }),
    ("import math\nx = 25", "import math", {
        ("x", "=", "25"): ((2, 2),),
    }),
    ("", "", {}),
], ids=["normal", "template", "empty"])
def test_extract_feature_ranges(code, template, expected):
    assert extract_feature_ranges(code, template) == expected


@pytest.mark.parametrize("code,feature,expected", [
    ("x = 25\ny = 10", ("=", "25", "y"), ((1, 2),)),
    ("x = 1\nx = 1", ("x", "=", "1"), ((1, 1), (2, 2))),
], ids=["multiline", "repeated"])
def test_extract_specific_feature_ranges(code, feature, expected):
    assert extract_feature_ranges(code)[feature] == expected
