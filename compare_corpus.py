
import json
from pathlib import Path
from dataclasses import asdict

from online_school.adapters.sources import JSONLSource
from online_school.adapters.repository import InMemorySubmissionRepository
from online_school.domain.service import SubmissionService
from online_school.domain.models import Assignment
from online_school.analyzers.comparison import ComprasionService


DATA_DIR = Path(__file__).resolve().parent / "data" / "lab2"


def main() -> None:
    repository = InMemorySubmissionRepository()
    submission_service = SubmissionService(repository)
    comparison_service = ComprasionService()

    source = JSONLSource(DATA_DIR / "submissions.jsonl")

    with source.open() as records:
        for record in records:
            if record.error is not None:
                raise ValueError(record.error)

            submission_service.accept(record.raw)

    assignments = {
        "task-1": Assignment(
            assignment_id="task-1",
            allowed_template="",
            requirements=(),
        ),
        "task-2": Assignment(
            assignment_id="task-2",
            allowed_template="def solve(numbers):",
            requirements=(),
        ),
    }

    compared = 0

    with (
        (DATA_DIR / "pairs.jsonl").open(
            "r", encoding="utf-8"
        ) as pairs_file,
        (DATA_DIR / "results.jsonl").open(
            "w", encoding="utf-8"
        ) as results_file,
    ):
        for line in pairs_file:
            if not line.strip():
                continue

            pair = json.loads(line)

            first = repository.get(
                pair["first_submission_id"]
            )

            second = repository.get(
                pair["second_submission_id"]
            )

            if first is None or second is None:
                raise ValueError("Сдача не найдена")

            assignment = assignments[pair["assignment_id"]]

            result = comparison_service.compare(
                first, second, assignment
            )

            output = {
                **pair,
                **asdict(result),
            }

            results_file.write(
                json.dumps(output, ensure_ascii=False) + "\n"
            )

            compared += 1

    print(f"Загружено сдач: {len(repository)}")
    print(f"Сравнено пар: {compared}")
    print("Результаты сохранены в results.jsonl")


if __name__ == "__main__":
    main()
