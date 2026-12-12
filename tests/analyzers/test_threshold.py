
import pytest

from online_school.analyzers.metrics import EvaluationMetrics
from online_school.analyzers.threshold import (
    DEFAULT_THRESHOLDS,
    select_threshold,
)


def test_default_thresholds():
    assert len(DEFAULT_THRESHOLDS) == 20
    assert DEFAULT_THRESHOLDS[0] == 0.05
    assert DEFAULT_THRESHOLDS[-1] == 1.0


@pytest.mark.parametrize(
    "pairs, thresholds, expected",
    [
        (
            [(True, 0.8), (False, 0.3)],
            [0.2, 0.5, 0.9],
            0.5,
        ),
        (
            [(True, 0.9), (False, 0.1)],
            [0.3, 0.5, 0.8],
            0.8,
        ),
        (
            [(True, 0.6), (False, 0.4)],
            [0.4, 0.6, 0.8],
            0.6,
        ),
        (
            [(True, 0.9), (True, 0.4),
             (False, 0.5), (False, 0.6)],
            [0.4, 0.9],
            0.9,
        ),
    ],
    ids=[
        "maximum_f1",
        "equal_metrics",
        "threshold_boundary",
        "precision_priority",
    ],
)
def test_select_threshold(pairs, thresholds, expected):
    result = select_threshold(pairs, thresholds)

    assert result.threshold == expected


@pytest.mark.parametrize(
    "pairs,thresholds",
    [
        ([], [0.5]),
        ([(True, None)], [0.5]),
        ([(True, 0.8)], []),
        ([(True, 0.8)], [-0.1]),
        ([(True, 0.8)], [1.1]),
    ],
    ids=[
        "empty_pairs",
        "undefined_score",
        "empty_thresholds",
        "negative_threshold",
        "threshold_above_one",
    ],
)
def test_invalid_selection(pairs, thresholds):
    with pytest.raises(ValueError):
        select_threshold(pairs, thresholds)


def test_threshold_metrics():
    pairs = [(True, 0.9), (False, 0.2)]

    result = select_threshold(iter(pairs))

    assert result.threshold == 0.9
    assert result.metrics == EvaluationMetrics(tp=1, tn=1)
    assert result.metrics.f1 == 1.0
