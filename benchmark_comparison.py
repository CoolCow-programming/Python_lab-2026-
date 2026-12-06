
import random
from statistics import median
from time import perf_counter
import tracemalloc
import platform

from online_school.domain.models import (
    Submission, Assignment, AIDeclaration,
)
from online_school.analyzers.comparison import ComprasionService
from online_school.analyzers.index import TokenIndex


SIZES = (100, 1000, 5000)
REPEATS = 3
SEED = 42
TOP_K = 5
THRESHOLD = 0.30

ASSIGNMENT = Assignment("task-1", "", ())
DECLARATION = AIDeclaration(False, None, None, True)


def generate_submissions(size):
    rng = random.Random(SEED)

    patterns = (
        "x = {}",
        "y = {} + 1",
        "print({})",
        "return_value = [{}]",
        "pass",
        "import math",
    )

    return [
        Submission(
            schema_version=1,
            submission_id=f"sub-{i:05d}",
            student_id=f"student-{i:05d}",
            assignment_id="task-1",
            submitted_at="2026-01-01T12:00:00Z",
            text="",
            code=(
                "y = 5 + 1"
                if i == 0
                else rng.choice(patterns).format(rng.randint(1, 10))
            ),
            template_id=None,
            ai_declaration=DECLARATION,
        )
        for i in range(size)
    ]


class CountingService(ComprasionService):
    def __init__(self):
        super().__init__()
        self.comparisons = 0

    def compare(self, *args, **kwargs):
        self.comparisons += 1
        return super().compare(*args, **kwargs)


def run_search(submissions, method):
    service = CountingService()
    first = submissions[0]

    if method == "baseline":
        results = service.top_k(
            first, submissions, ASSIGNMENT, k=TOP_K
        )
    else:
        index = TokenIndex()
        index.build(submissions, ASSIGNMENT)

        results = service.top_k_indexed(
            first, submissions, ASSIGNMENT, index, k=TOP_K
        )

    return results, service.comparisons


def measure(submissions, method):
    times = []
    peaks = []
    counts = []

    for _ in range(REPEATS):
        start = perf_counter()
        results, count = run_search(submissions, method)
        times.append(perf_counter() - start)
        counts.append(count)

        tracemalloc.start()
        try:
            run_search(submissions, method)
            _, peak = tracemalloc.get_traced_memory()
            peaks.append(peak / 1024 / 1024)
        finally:
            tracemalloc.stop()

    return {
        "time": median(times),
        "memory": median(peaks),
        "comparisons": median(counts),
        "ids": {
            result.second_submission_id
            for result in results
        },
        "relevant_ids": {
            result.second_submission_id
            for result in results
            if result.score is not None and result.score >= THRESHOLD
        },
        "scores": [result.score for result in results],
    }


def main():
    print(f"Python: {platform.python_version()}")
    print(f"OS: {platform.platform()}")
    print(f"Processor: {platform.processor()}")
    print(f"Seed: {SEED}")
    print(f"Repeats: {REPEATS}")
    print(f"Top-k: {TOP_K}")
    print(f"Index version: {TokenIndex.VERSION}")

    for size in SIZES:
        submissions = generate_submissions(size)
        print(f"\nПоисковый запрос: {submissions[0].code!r}")

        baseline = measure(submissions, "baseline")
        indexed = measure(submissions, "indexed")

        print(f"\nКоличество сдач: {size}")

        for name, result in (
            ("Baseline", baseline),
            ("Indexed", indexed),
        ):
            print(
                f"{name}: "
                f"{result['time']:.6f} с | "
                f"{result['memory']:.3f} MiB | "
                f"сравнений: {result['comparisons']}"
            )

        speedup = baseline["time"] / indexed["time"]

        common = baseline["ids"] & indexed["ids"]
        recall = (
            len(common) / len(baseline["ids"])
            if baseline["ids"] else None
        )

        print(f"Speedup: {speedup:.3f}x")
        print(f"Top-k recall: {recall}")
        relevant_common = (
            baseline["relevant_ids"] & indexed["relevant_ids"]
        )

        relevant_recall = (
            len(relevant_common) / len(baseline["relevant_ids"])
            if baseline["relevant_ids"] else None
        )

        print(f"Relevant top-k recall: {relevant_recall}")
        print(f"Baseline scores: {baseline['scores']}")
        print(f"Indexed scores: {indexed['scores']}")


if __name__ == "__main__":
    main()
