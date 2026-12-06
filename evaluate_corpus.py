
import json
from pathlib import Path

from online_school.analyzers.metrics import (
    EvaluationMetrics,
    evaluate,
)
from online_school.analyzers.threshold import select_threshold
from online_school.adapters.sources import JSONLSource
from online_school.adapters.repository import InMemorySubmissionRepository
from online_school.domain.service import SubmissionService
from online_school.domain.models import Assignment
from online_school.analyzers.index import TokenIndex
from online_school.analyzers.metrics import review_required


DATA_DIR = Path(__file__).resolve().parent / "data" / "lab2"


def load_results() -> list[dict]:
    with (DATA_DIR / "results.jsonl").open(
        "r", encoding="utf-8"
    ) as file:
        return [
            json.loads(line)
            for line in file
            if line.strip()
        ]


def get_pairs(
    results: list[dict],
    split: str,
) -> list[tuple[bool, float | None]]:
    return [
        (row["derivation_relation"], row["score"])
        for row in results
        if row["split"] == split
    ]


def print_metrics(
    title: str,
    metrics: EvaluationMetrics,
) -> None:
    print(f"\n{title}")
    print(f"Количество пар: {metrics.total}")
    print(f"TP: {metrics.tp} | FP: {metrics.fp}")
    print(f"FN: {metrics.fn} | TN: {metrics.tn}")
    print(f"Undefined: {metrics.undefined}")

    for name in ("precision", "recall", "f1", "undefined_rate"):
        value = getattr(metrics, name)
        formatted = f"{value:.4f}" if value is not None else "None"
        print(f"{name}: {formatted}")


def build_indexes():
    repository = InMemorySubmissionRepository()
    service = SubmissionService(repository)

    source = JSONLSource(DATA_DIR / "submissions.jsonl")

    with source.open() as records:
        for record in records:
            if record.error is not None:
                raise ValueError(record.error)

            service.accept(record.raw)

    assignments = {
        "task-1": Assignment("task-1", "", ()),
        "task-2": Assignment(
            "task-2", "def solve(numbers):", ()
        ),
    }

    indexes = {}

    for assignment_id, assignment in assignments.items():
        index = TokenIndex()
        index.build(repository.all(), assignment)
        indexes[assignment_id] = index

    return repository, assignments, indexes


def evaluate_indexed(results, threshold):
    repository, assignments, indexes = build_indexes()

    pairs = []
    retained = 0
    relevant = 0
    found_relevant = 0

    for row in results:
        if row["split"] != "evaluation":
            continue

        assignment_id = row["assignment_id"]
        assignment = assignments[assignment_id]
        index = indexes[assignment_id]

        first = repository.get(row["first_submission_id"])
        second = repository.get(row["second_submission_id"])

        if first is None or second is None:
            raise ValueError("Сдача не найдена")

        candidates = index.find_candidates(first, assignment)
        found = second.submission_id in candidates

        retained += int(found)

        score = row["score"]
        actual = row["derivation_relation"]

        if review_required(score, threshold) is True:
            relevant += 1
            found_relevant += int(found)

        indexed_score = score if found or score is None else 0.0
        pairs.append((actual, indexed_score))

    metrics = evaluate(pairs, threshold)

    candidate_recall = (
        found_relevant / relevant if relevant else None
    )

    print_metrics("Evaluation — indexed", metrics)

    print(f"Версия индекса: {TokenIndex.VERSION}")
    print(f"Всего пар: {len(pairs)}")
    print(f"Сохранено кандидатов: {retained}")
    print(f"Отфильтровано пар: {len(pairs) - retained}")
    print(f"Candidate recall: {candidate_recall}")


def print_errors(results, threshold):
    print("\nАнализ ошибок — baseline")

    for row in results:
        if row["split"] != "evaluation":
            continue

        actual = row["derivation_relation"]
        predicted = review_required(row["score"], threshold)

        if predicted is None:
            error_type = "Undefined"
        elif actual == predicted:
            continue
        else:
            error_type = "FN" if actual else "FP"

        print(
            f"\n{row['pair_id']} | {error_type}"
            f"\nСдачи: {row['first_submission_id']}"
            f" и {row['second_submission_id']}"
            f"\nScore: {row['score']}"
            f"\nThreshold: {threshold}"
            f"\nTemplate only: {row['template_only']}"
            f"\nОбщие 3-граммы: {row['intersection_size']}"
            f"\nВсего 3-грамм: {row['union_size']}"
        )


def print_template_results(results, threshold):
    print("\nПары с разрешённым шаблоном")

    for row in results:
        if row["split"] != "evaluation":
            continue

        if not row["template_only"]:
            continue

        predicted = review_required(row["score"], threshold)

        print(
            f"{row['pair_id']} | "
            f"Score: {row['score']} | "
            f"Review required: {predicted}"
        )


def main() -> None:
    results = load_results()

    tuning = get_pairs(results, "tuning")
    evaluation = get_pairs(results, "evaluation")

    if not tuning or not evaluation:
        raise ValueError("Отсутствует одна из выборок")

    selected = select_threshold(tuning)

    print(f"Выбранный порог: {selected.threshold:.2f}")
    print_metrics("Tuning", selected.metrics)

    metrics = evaluate(evaluation, selected.threshold)
    print_metrics("Evaluation — baseline", metrics)
    evaluate_indexed(results, selected.threshold)
    print_errors(results, selected.threshold)
    print_template_results(results, selected.threshold)

if __name__ == "__main__":
    main()
