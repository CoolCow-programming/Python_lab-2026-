
import pytest

from online_school.analyzers.metrics import (
    EvaluationMetrics,
    safe_divide,
    review_required,
    evaluate,
)


@pytest.mark.parametrize(
    "numerator, denominator, expected",
    [
        (1, 2, 0.5),
        (0, 5, 0.0),
        (5, 5, 1.0),
        (1, 0, None),
        (0, 0, None),
    ],
)
def test_safe_divide(numerator, denominator, expected):
    assert safe_divide(numerator, denominator) == expected


@pytest.mark.parametrize(
    "score, threshold, expected",
    [
        (1.0, 0.5, True),
        (0.8, 0.5, True),
        (0.5, 0.5, True),
        (0.3, 0.5, False),
        (0.0, 0.5, False),
        (None, 0.5, None),
        (0.0, 0.0, True),
        (1.0, 1.0, True),
    ],
)
def test_review_required(score, threshold, expected):
    assert review_required(score, threshold) is expected


@pytest.mark.parametrize("threshold", [-0.1, 1.1])
def test_invalid_threshold(threshold):
    with pytest.raises(ValueError):
        review_required(0.5, threshold)

    with pytest.raises(ValueError):
        evaluate([], threshold)


@pytest.mark.parametrize(
    "actual, score, expected",
    [
        (True, 0.9, EvaluationMetrics(tp=1)),
        (False, 0.9, EvaluationMetrics(fp=1)),
        (False, 0.1, EvaluationMetrics(tn=1)),
        (True, 0.1, EvaluationMetrics(fn=1)),
        (True, None, EvaluationMetrics(undefined=1)),
        (False, None, EvaluationMetrics(undefined=1)),
    ],
    ids=["tp", "fp", "tn", "fn", "undefined_positive", "undefined_negative"],
)
def test_evaluate_pair(actual, score, expected):
    assert evaluate([(actual, score)], 0.5) == expected


@pytest.mark.parametrize(
    "metrics, precision, recall, f1, undefined_rate",
    [
        (EvaluationMetrics(2, 0, 2, 0), 1.0, 1.0, 1.0, 0.0),
        (EvaluationMetrics(1, 1, 1, 1), 0.5, 0.5, 0.5, 0.0),
        (EvaluationMetrics(0, 0, 2, 2), None, 0.0, 0.0, 0.0),
        (EvaluationMetrics(undefined=2), None, None, None, 1.0),
        (EvaluationMetrics(), None, None, None, None),
        (EvaluationMetrics(3, 1, 2, 1, 1), 0.75, 0.75, 0.75, 0.125),
    ],
)
def test_metrics(metrics, precision, recall, f1, undefined_rate):
    assert metrics.precision == precision
    assert metrics.recall == recall
    assert metrics.f1 == f1
    assert metrics.undefined_rate == undefined_rate


@pytest.mark.parametrize(
    "pairs, expected, total, undefined_rate",
    [
        (
            [
                (True, 0.9),
                (False, 0.8),
                (False, 0.1),
                (True, 0.3),
                (True, None),
            ],
            EvaluationMetrics(1, 1, 1, 1, 1),
            5,
            0.2,
        ),
        ([], EvaluationMetrics(), 0, None),
    ],
    ids=["multiple_pairs", "empty"],
)
def test_evaluate(pairs, expected, total, undefined_rate):
    result = evaluate(iter(pairs), threshold=0.5)

    assert result == expected
    assert result.total == total
    assert result.undefined_rate == undefined_rate
