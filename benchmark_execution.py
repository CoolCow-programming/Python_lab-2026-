
import asyncio
import platform
import statistics

from concurrent.futures import (
    ThreadPoolExecutor,
    ProcessPoolExecutor,
)
from dataclasses import dataclass
from time import perf_counter
from uuid import uuid4

from online_school.adapters.async_analyzer import (
    AsyncAnalyzerAdapter,
)
from online_school.adapters.job_repository import (
    InMemoryJobRepository,
)
from online_school.adapters.slow_analyzer import SlowAnalyzer

from online_school.domain.analysis import (
    AnalysisContext,
    AnalysisReport,
    Finding,
    analysis_config_hash,
    make_report,
)
from online_school.domain.hashing import submission_hash
from online_school.domain.job import AnalysisJob, JobStatus
from online_school.domain.models import Assignment, Submission
from online_school.domain.validation import parse_submission

from online_school.execution.executor import (
    JobExecutor,
    JobRequest,
)


# ==================== Настройки ====================


JOB_COUNT = 20
CONCURRENCY_LIMITS = (1, 3, 5)
REPEATS = 3

IO_DELAY = 0.1
CPU_ITERATIONS = 1_000_000


# ==================== CPU-анализатор ====================


class CpuAnalyzer:
    analyzer_id = "benchmark-cpu"
    analyzer_version = "1.0"

    def __init__(self, iterations: int) -> None:
        self.iterations = iterations

    def analyze(
        self,
        submission: Submission,
        context: AnalysisContext,
    ) -> AnalysisReport:
        result = 0

        for number in range(self.iterations):
            result += (number * number) % 97

        return make_report(
            submission=submission,
            context=context,
            analyzer_id=self.analyzer_id,
            version=self.analyzer_version,
            findings=(
                Finding(
                    kind="rubric_feedback",
                    score=None,
                    evidence=(),
                    explanation=f"CPU result: {result}",
                ),
            ),
        )


# ==================== Результаты измерений ====================


@dataclass(frozen=True, slots=True)
class BenchmarkResult:
    workload: str
    concurrency_limit: int
    job_count: int
    wall_time: float
    succeeded: int
    failed: int
    timed_out: int
    cancelled: int

    @property
    def throughput(self) -> float:
        return self.succeeded / self.wall_time


# ==================== Тестовые данные ====================


def make_submissions() -> tuple[Submission, ...]:
    return tuple(
        parse_submission(
            {
                "schema_version": 1,
                "submission_id": f"sub-{number}",
                "student_id": f"student-{number}",
                "assignment_id": "benchmark-assignment",
                "submitted_at": "2026-01-01T12:00:00Z",
                "text": "Benchmark submission",
                "code": "print('Hello, world!')",
                "template_id": None,
                "ai_declaration": {
                    "used": False,
                    "tool": None,
                    "purpose": None,
                    "verified_by_student": True,
                },
            }
        )
        for number in range(JOB_COUNT)
    )


def make_context() -> AnalysisContext:
    assignment = Assignment(
        assignment_id="benchmark-assignment",
        allowed_template="",
        requirements=(),
    )

    return AnalysisContext(
        assignment=assignment,
    )


# ==================== Один эксперимент ====================


async def run_benchmark(
    workload: str,
    concurrency_limit: int,
    submissions: tuple[Submission, ...],
    context: AnalysisContext,
) -> BenchmarkResult:
    repository = InMemoryJobRepository()

    executor = JobExecutor(
        repository=repository,
        concurrency_limit=concurrency_limit,
        queue_limit=len(submissions),
        timeout=60.0,
    )

    pool = None

    # Асинхронная I/O-нагрузка.
    if workload == "IO":
        analyzer = SlowAnalyzer(
            delay=IO_DELAY,
        )

    # Вычислительная нагрузка.
    elif workload in ("CPU-THREAD", "CPU-PROCESS"):

        if workload == "CPU-THREAD":
            pool = ThreadPoolExecutor(
                max_workers=concurrency_limit,
            )

        else:
            pool = ProcessPoolExecutor(
                max_workers=concurrency_limit,
            )

        analyzer = AsyncAnalyzerAdapter(
            analyzer=CpuAnalyzer(CPU_ITERATIONS),
            executor=pool,
        )

    else:
        raise ValueError(
            f"Неизвестная нагрузка: {workload}"
        )

    try:
        config_hash = analysis_config_hash(
            context,
            analyzer.analyzer_id,
            analyzer.analyzer_version,
        )

        requests = []

        # Подготовка заданий.
        for submission in submissions:
            job = AnalysisJob(
                job_id=str(uuid4()),
                submission_id=submission.submission_id,
                submission_hash=submission_hash(submission),
                analyzer_id=analyzer.analyzer_id,
                config_hash=config_hash,
            )

            requests.append(
                JobRequest(
                    job=job,
                    submission=submission,
                    context=context,
                    analyzer=analyzer,
                )
            )

        # Начало измерения.
        started_at = perf_counter()

        # Постановка заданий в очередь.
        for request in requests:
            executor.submit(request)

        # Запуск исполнителя.
        await executor.start()

        # Ожидание завершения всех заданий.
        await executor.join()

        # Конец измерения.
        wall_time = perf_counter() - started_at

        jobs = repository.all()

        # Подсчёт результатов.
        succeeded = sum(
            job.status == JobStatus.SUCCEEDED
            for job in jobs
        )

        failed = sum(
            job.status == JobStatus.FAILED
            for job in jobs
        )

        timed_out = sum(
            job.status == JobStatus.TIMED_OUT
            for job in jobs
        )

        cancelled = sum(
            job.status == JobStatus.CANCELLED
            for job in jobs
        )

        assert (
            succeeded + failed + timed_out + cancelled
            == len(submissions)
        )

        return BenchmarkResult(
            workload=workload,
            concurrency_limit=concurrency_limit,
            job_count=len(submissions),
            wall_time=wall_time,
            succeeded=succeeded,
            failed=failed,
            timed_out=timed_out,
            cancelled=cancelled,
        )

    finally:
        try:
            await executor.shutdown()

        finally:
            if pool is not None:
                pool.shutdown(wait=True)


# ==================== Серия экспериментов ====================


async def main() -> None:
    print(f"Python: {platform.python_version()}")
    print(f"Platform: {platform.platform()}")
    print(f"Jobs: {JOB_COUNT}")
    print(f"Repeats: {REPEATS}")
    print(f"IO delay: {IO_DELAY} s")
    print(f"CPU iterations: {CPU_ITERATIONS:,}")

    submissions = make_submissions()
    context = make_context()

    cpu_thread_baseline = None

    for workload in (
        "IO",
        "CPU-THREAD",
        "CPU-PROCESS",
    ):
        print(f"\nWorkload: {workload}")

        print(
            f"{'Workers':>8}"
            f"{'Time (s)':>12}"
            f"{'Jobs/s':>12}"
            f"{'Speedup':>10}"
            f"{'OK':>6}"
            f"{'Failed':>8}"
            f"{'Timeout':>9}"
            f"{'Cancel':>8}"
        )

        baseline_time = None

        for limit in CONCURRENCY_LIMITS:
            results = []

            # Повторяем эксперимент несколько раз.
            for _ in range(REPEATS):
                result = await run_benchmark(
                    workload=workload,
                    concurrency_limit=limit,
                    submissions=submissions,
                    context=context,
                )

                results.append(result)

            # Выбираем медианный эксперимент.
            median_result = sorted(
                results,
                key=lambda item: item.wall_time,
            )[len(results) // 2]

            median_time = statistics.median(
                result.wall_time
                for result in results
            )

            # Baseline текущего вида нагрузки.
            if baseline_time is None:
                baseline_time = median_time

            # Сохраняем CPU baseline с одним потоком.
            if workload == "CPU-THREAD" and limit == 1:
                cpu_thread_baseline = median_time

            # Процессы сравниваем с одним потоком.
            if workload == "CPU-PROCESS":
                assert cpu_thread_baseline is not None

                speedup = (
                    cpu_thread_baseline / median_time
                )

            else:
                speedup = baseline_time / median_time

            # Вывод результатов.
            print(
                f"{limit:>8}"
                f"{median_time:>12.6f}"
                f"{median_result.throughput:>12.2f}"
                f"{speedup:>10.3f}"
                f"{median_result.succeeded:>6}"
                f"{median_result.failed:>8}"
                f"{median_result.timed_out:>9}"
                f"{median_result.cancelled:>8}"
            )

            # Проверяем все повторения.
            for repeat_no, result in enumerate(
                results,
                start=1,
            ):
                if result.succeeded != JOB_COUNT:
                    print(
                        "WARNING: not all jobs succeeded "
                        f"(workers={limit}, "
                        f"repeat={repeat_no})"
                    )


# ==================== Точка входа ====================


if __name__ == "__main__":
    asyncio.run(main())
