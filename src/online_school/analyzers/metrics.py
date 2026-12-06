
from dataclasses import dataclass
from collections.abc import Iterable


def safe_divide(
    numerator: int,
    denominator: int,
) -> float | None:
    if denominator == 0:
        return None

    return numerator / denominator


@dataclass(frozen=True, slots=True)
class EvaluationMetrics:
    tp: int = 0
    fp: int = 0
    tn: int = 0
    fn: int = 0
    undefined: int = 0

    @property
    def total(self) -> int:
        return (
            self.tp + self.fp + self.tn
            + self.fn + self.undefined
        )

    @property
    def precision(self) -> float | None:
        return safe_divide(
            self.tp, self.tp + self.fp
        )

    @property
    def recall(self) -> float | None:
        return safe_divide(
            self.tp, self.tp + self.fn
        )

    @property
    def f1(self) -> float | None:
        return safe_divide(
            2 * self.tp,
            2 * self.tp + self.fp + self.fn,
        )

    @property
    def undefined_rate(self) -> float | None:
        return safe_divide(
            self.undefined, self.total
        )


def review_required(
    score: float | None,
    threshold: float,
) -> bool | None:
    if not 0 <= threshold <= 1:
        raise ValueError("Порог должен быть от 0 до 1")

    if score is None:
        return None

    return score >= threshold


def evaluate(
    pairs: Iterable[tuple[bool, float | None]],
    threshold: float,
) -> EvaluationMetrics:
    if not 0 <= threshold <= 1:
        raise ValueError("Порог должен быть от 0 до 1")

    tp = fp = tn = fn = undefined = 0

    for actual, score in pairs:
        predicted = review_required(score, threshold)

        if predicted is None:
            undefined += 1
        elif actual and predicted:
            tp += 1
        elif not actual and predicted:
            fp += 1
        elif actual and not predicted:
            fn += 1
        else:
            tn += 1

    return EvaluationMetrics(
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        undefined=undefined,
    )
