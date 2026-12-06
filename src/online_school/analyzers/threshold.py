
from dataclasses import dataclass
from collections.abc import Iterable

from .metrics import EvaluationMetrics, evaluate


DEFAULT_THRESHOLDS = tuple(
    i / 20 for i in range(1, 21)
)


@dataclass(frozen=True, slots=True)
class ThresholdResult:
    threshold: float
    metrics: EvaluationMetrics


def select_threshold(
    pairs: Iterable[tuple[bool, float | None]],
    thresholds: Iterable[float] = DEFAULT_THRESHOLDS,
) -> ThresholdResult:
    pairs = tuple(pairs)

    if not pairs:
        raise ValueError("Выборка не должна быть пустой")

    results = [
        ThresholdResult(
            threshold=threshold,
            metrics=evaluate(pairs, threshold),
        )
        for threshold in thresholds
    ]

    valid_results = [
        result for result in results
        if result.metrics.f1 is not None
    ]

    if not valid_results:
        raise ValueError("Не удалось подобрать порог")

    return max(
        valid_results,
        key=lambda result: (
            result.metrics.f1,
            result.metrics.precision
            if result.metrics.precision is not None
            else -1.0,
            result.threshold,
        ),
    )
