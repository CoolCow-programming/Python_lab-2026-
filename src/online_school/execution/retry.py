import math
import random
from dataclasses import dataclass

from .errors import FailureKind, classify_error


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay: float = 0.5
    max_delay: float = 10.0
    jitter: float = 0.2

    def __post_init__(self) -> None:
        if type(self.max_attempts) is not int or self.max_attempts < 1:
            raise ValueError("max_attempts должен быть целым числом >= 1")

        if not math.isfinite(self.base_delay) or self.base_delay <= 0:
            raise ValueError("base_delay должен быть положительным")

        if not math.isfinite(self.max_delay
                             ) or self.max_delay < self.base_delay:
            raise ValueError("max_delay должен быть >= base_delay")

        if not 0 <= self.jitter <= 1:
            raise ValueError("jitter должен быть от 0 до 1")

    def should_retry(
        self,
        error: Exception,
        attempt_no: int,
    ) -> bool:
        if attempt_no < 1:
            raise ValueError("attempt_no должен быть >= 1")

        return (
            attempt_no < self.max_attempts
            and classify_error(error) == FailureKind.TRANSIENT
        )

    def delay(
        self,
        attempt_no: int,
        *,
        rng: random.Random | None = None,
    ) -> float:
        if attempt_no < 1:
            raise ValueError("attempt_no должен быть >= 1")

        try:
            backoff = math.ldexp(self.base_delay, attempt_no - 1)
        except OverflowError:
            backoff = self.max_delay

        backoff = min(backoff, self.max_delay)

        if self.jitter == 0:
            return backoff

        generator = rng if rng is not None else random
        offset = generator.uniform(-self.jitter, self.jitter)

        return min(
            self.max_delay,
            backoff * (1 + offset),
        )
