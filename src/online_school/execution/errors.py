from enum import StrEnum


class FailureKind(StrEnum):
    PERMANENT = "permanent"
    TRANSIENT = "transient"


class PermanentError(RuntimeError):
    """Ошибка, повтор выполнения которой не имеет смысла."""


class TransientError(RuntimeError):
    """Временная ошибка, допускающая повтор выполнения."""


def classify_error(error: Exception) -> FailureKind:
    if isinstance(error, (TransientError, TimeoutError, ConnectionError)):
        return FailureKind.TRANSIENT

    return FailureKind.PERMANENT
