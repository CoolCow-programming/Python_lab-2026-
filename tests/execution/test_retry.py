import random

import pytest

from online_school.execution.errors import (
    PermanentError,
    TransientError,
)
from online_school.execution.retry import RetryPolicy


def test_default_policy():
    policy = RetryPolicy()

    assert policy.max_attempts == 3
    assert policy.base_delay == 0.5
    assert policy.max_delay == 10.0
    assert policy.jitter == 0.2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_attempts": 0},
        {"max_attempts": -1},
        {"max_attempts": 1.5},
        {"max_attempts": True},
        {"base_delay": 0},
        {"base_delay": -1},
        {"base_delay": float("inf")},
        {"base_delay": float("nan")},
        {"max_delay": 0.1},
        {"max_delay": float("inf")},
        {"max_delay": float("nan")},
        {"jitter": -0.1},
        {"jitter": 1.1},
        {"jitter": float("nan")},
    ],
)
def test_invalid_policy(kwargs):
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)


@pytest.mark.parametrize(
    "attempt_no, expected",
    [
        (1, True),
        (2, True),
        (3, False),
        (4, False),
    ],
)
def test_transient_error_retry(attempt_no, expected):
    policy = RetryPolicy()

    assert policy.should_retry(
        TransientError(), attempt_no
    ) is expected


@pytest.mark.parametrize(
    "error",
    [
        PermanentError(),
        ValueError(),
        TypeError(),
        RuntimeError(),
    ],
)
def test_permanent_error_no_retry(error):
    policy = RetryPolicy()

    assert not policy.should_retry(error, 1)


def test_timeout_retry():
    assert RetryPolicy().should_retry(TimeoutError(), 1)


def test_connection_error_retry():
    assert RetryPolicy().should_retry(ConnectionError(), 1)


def test_single_attempt():
    policy = RetryPolicy(max_attempts=1)

    assert not policy.should_retry(TransientError(), 1)


@pytest.mark.parametrize(
    "attempt_no, expected",
    [
        (1, 0.5),
        (2, 1.0),
        (3, 2.0),
        (4, 4.0),
        (5, 8.0),
        (6, 10.0),
        (100, 10.0),
        (10000, 10.0),
    ],
)
def test_exponential_backoff(attempt_no, expected):
    policy = RetryPolicy(jitter=0)

    assert policy.delay(attempt_no) == expected


@pytest.mark.parametrize("attempt_no", [1, 2, 3, 4, 5, 6])
def test_jitter_bounds(attempt_no):
    policy = RetryPolicy(jitter=0.2)
    rng = random.Random(42)

    backoff = min(
        policy.max_delay,
        policy.base_delay * 2 ** (attempt_no - 1),
    )

    lower = backoff * (1 - policy.jitter)
    upper = min(
        policy.max_delay,
        backoff * (1 + policy.jitter),
    )

    for _ in range(100):
        delay = policy.delay(attempt_no, rng=rng)

        assert lower <= delay <= upper


def test_jitter_reproducibility():
    policy = RetryPolicy()

    first_rng = random.Random(42)
    second_rng = random.Random(42)

    first = [
        policy.delay(1, rng=first_rng)
        for _ in range(10)
    ]

    second = [
        policy.delay(1, rng=second_rng)
        for _ in range(10)
    ]

    assert first == second


def test_jitter_changes_delay():
    policy = RetryPolicy(jitter=0.2)
    rng = random.Random(42)

    delays = {
        policy.delay(1, rng=rng)
        for _ in range(10)
    }

    assert len(delays) > 1


@pytest.mark.parametrize("attempt_no", [0, -1])
def test_invalid_retry_attempt(attempt_no):
    policy = RetryPolicy()

    with pytest.raises(ValueError):
        policy.should_retry(TransientError(), attempt_no)


@pytest.mark.parametrize("attempt_no", [0, -1])
def test_invalid_delay_attempt(attempt_no):
    policy = RetryPolicy()

    with pytest.raises(ValueError):
        policy.delay(attempt_no)
