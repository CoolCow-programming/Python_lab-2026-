import asyncio

import pytest

from online_school.execution.errors import (
    FailureKind,
    PermanentError,
    TransientError,
    classify_error,
)


@pytest.mark.parametrize(
    "error",
    [
        PermanentError("Invalid submission"),
        ValueError("Invalid value"),
        TypeError("Invalid type"),
        KeyError("Missing key"),
        RuntimeError("Unknown error"),
        AttributeError("Missing attribute"),
        NotImplementedError(),
        ZeroDivisionError(),
    ],
)
def test_permanent_errors(error):
    assert classify_error(error) == FailureKind.PERMANENT


@pytest.mark.parametrize(
    "error",
    [
        TransientError("Temporary failure"),
        TimeoutError("Timeout"),
        ConnectionError("Connection lost"),
        ConnectionResetError(),
        ConnectionRefusedError(),
        ConnectionAbortedError(),
        BrokenPipeError(),
    ],
)
def test_transient_errors(error):
    assert classify_error(error) == FailureKind.TRANSIENT


def test_failure_kind_values():
    assert FailureKind.PERMANENT.value == "permanent"
    assert FailureKind.TRANSIENT.value == "transient"


def test_permanent_error_inheritance():
    assert issubclass(PermanentError, RuntimeError)


def test_transient_error_inheritance():
    assert issubclass(TransientError, RuntimeError)


def test_cancelled_error_is_not_regular_exception():
    assert not issubclass(asyncio.CancelledError, Exception)


def test_unknown_error_is_permanent():
    class UnknownError(Exception):
        pass

    assert classify_error(UnknownError()) == FailureKind.PERMANENT
