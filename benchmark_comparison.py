
from time import perf_counter

from online_school.domain.models import (
    Submission,
    Assignment,
    AIDeclaration,
)
from online_school.analyzers.comparison import ComprasionService


def make_submission(index: int) -> Submission:
    return Submission(
        schema_version=1,
        submission_id=f"sub-{index}",
        student_id=f"student-{index}",
        assignment_id="task-1",
        submitted_at="2026-01-01T12:00:00Z",
        text="",
        code=f"def solve(x):\n    return x + {index}",
        template_id=None,
        ai_declaration=AIDeclaration(
            used=False,
            tool=None,
            purpose=None,
            verified_by_student=True,
        ),
    )


def benchmark(size: int) -> None:
    submissions = [
        make_submission(index)
        for index in range(size)
    ]

    assignment = Assignment(
        assignment_id="task-1",
        allowed_template="",
        requirements=(),
    )

    service = ComprasionService()

    start = perf_counter()

    results = service.top_k(
        submissions[0],
        submissions,
        assignment,
        k=5,
    )

    elapsed = perf_counter() - start

    print(
        f"Сдач: {size:5d} | "
        f"Сравнений: {size - 1:5d} | "
        f"Время: {elapsed:.6f} с | "
        f"Найдено: {len(results)}"
    )


def main() -> None:
    for size in (30, 100, 500, 1000):
        benchmark(size)


if __name__ == "__main__":
    main()
