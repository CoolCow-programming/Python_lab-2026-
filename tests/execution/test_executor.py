
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from online_school.adapters.async_analyzer import AsyncAnalyzerAdapter
from online_school.adapters.job_repository import InMemoryJobRepository
from online_school.adapters.slow_analyzer import SlowAnalyzer
from online_school.analyzers.length import LengthAnalyzer
from online_school.domain.analysis import AnalysisReport
from online_school.domain.job import JobStatus
from online_school.execution.executor import (
    JobExecutor,
    JobRequest,
    QueueFullError,
)


# ============================================================
# Вспомогательные анализаторы
# ============================================================


class CountingAnalyzer(SlowAnalyzer):
    def __init__(self, limit):
        super().__init__()

        self.limit = limit
        self.active = 0
        self.max_active = 0
        self.started_count = 0
        self.finished_count = 0

        self.limit_reached = asyncio.Event()
        self.release = asyncio.Event()

    async def analyze(self, submission, context):
        self.active += 1
        self.started_count += 1
        self.max_active = max(self.max_active, self.active)

        if self.active >= self.limit:
            self.limit_reached.set()

        try:
            await self.release.wait()
            return await super().analyze(submission, context)

        finally:
            self.active -= 1
            self.finished_count += 1


class BlockingAnalyzer(LengthAnalyzer):
    def __init__(self):
        super().__init__()

        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    def analyze(self, submission, context):
        self.started.set()

        try:
            if not self.release.wait(timeout=10):
                raise TimeoutError("Не получен сигнал завершения")

            return super().analyze(submission, context)

        finally:
            self.finished.set()


class TimeoutErrorAnalyzer(SlowAnalyzer):
    async def analyze(self, submission, context):
        raise TimeoutError("Внутренняя ошибка анализатора")


# ============================================================
# Фикстуры
# ============================================================


@pytest.fixture
def repository():
    return InMemoryJobRepository()


@pytest.fixture
def make_executor(repository):
    def factory(**kwargs):
        defaults = {
            "concurrency_limit": 3,
            "queue_limit": 20,
            "timeout": 2.0,
        }

        return JobExecutor(
            repository=repository,
            **(defaults | kwargs),
        )

    return factory


@pytest.fixture
def executor(make_executor):
    return make_executor()


@pytest.fixture
def make_request(
    make_job,
    valid_submission,
    analysis_content,
):
    def factory(job_id="job-1", analyzer=None):
        if analyzer is None:
            analyzer = SlowAnalyzer()

        job = make_job(
            job_id=job_id,
            submission_id=valid_submission.submission_id,
            analyzer_id=analyzer.analyzer_id,
        )

        return JobRequest(
            job=job,
            submission=valid_submission,
            context=analysis_content,
            analyzer=analyzer,
        )

    return factory


# ============================================================
# Вспомогательные функции
# ============================================================


async def wait_until(predicate, timeout=3.0):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0)


async def wait_for_status(
    executor,
    job_id,
    expected_status,
    timeout=3.0,
):
    await wait_until(
        lambda: executor.get_job(job_id).status == expected_status,
        timeout=timeout,
    )

    return executor.get_job(job_id)


async def join_executor(executor):
    await asyncio.wait_for(executor.join(), timeout=5)


async def shutdown_executor(executor):
    await asyncio.wait_for(executor.shutdown(), timeout=5)


def assert_idle(executor):
    assert executor.queue_size == 0
    assert executor.running_count == 0


def assert_terminal(
    executor,
    job_id,
    expected_status,
):
    job = executor.get_job(job_id)

    assert job is not None
    assert job.status == expected_status
    assert job.is_terminal
    assert job.finished_at is not None

    return job


# ============================================================
# Конфигурация
# ============================================================


@pytest.mark.parametrize(
    "kwargs",
    [
        {"concurrency_limit": 0},
        {"concurrency_limit": -1},
        {"queue_limit": 0},
        {"queue_limit": -1},
        {"timeout": 0},
        {"timeout": -1},
        {"timeout": float("inf")},
        {"timeout": float("-inf")},
        {"timeout": float("nan")},
    ],
)
def test_invalid_configuration(repository, kwargs):
    with pytest.raises(ValueError):
        JobExecutor(repository, **kwargs)


def test_initial_state(executor):
    assert_idle(executor)


# ============================================================
# Постановка заданий
# ============================================================


def test_submit(executor, repository, make_request):
    request = make_request()

    job = executor.submit(request)

    assert job == request.job
    assert job.status == JobStatus.PENDING
    assert executor.queue_size == 1
    assert executor.running_count == 0

    assert repository.get(job.job_id) == job
    assert executor.get_report(job.job_id) is None
    assert executor.get_error(job.job_id) is None


def test_duplicate_job(executor, repository, make_request):
    request = make_request()

    executor.submit(request)

    with pytest.raises(ValueError):
        executor.submit(request)

    assert len(repository) == 1
    assert executor.queue_size == 1


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.RUNNING,
        JobStatus.CANCELLED,
    ],
)
def test_submit_non_pending_job(
    executor,
    make_request,
    status,
):
    request = make_request()

    request = replace(
        request,
        job=request.job.transition(status),
    )

    with pytest.raises(ValueError):
        executor.submit(request)

    assert_idle(executor)


def test_unknown_job(executor):
    assert executor.get_job("unknown") is None
    assert executor.get_report("unknown") is None
    assert executor.get_error("unknown") is None
    assert executor.cancel("unknown") is False


# ============================================================
# Ограничение очереди
# ============================================================


@pytest.mark.parametrize("queue_limit", [1, 3, 20])
def test_queue_overflow(
    repository,
    make_executor,
    make_request,
    queue_limit,
):
    executor = make_executor(queue_limit=queue_limit)

    for i in range(queue_limit):
        executor.submit(make_request(f"job-{i}"))

    with pytest.raises(QueueFullError):
        executor.submit(make_request("rejected-job"))

    assert executor.queue_size == queue_limit
    assert len(repository) == queue_limit
    assert repository.get("rejected-job") is None


def test_queue_overflow_with_running_job(
    repository,
    make_executor,
    make_request,
):
    async def scenario():
        executor = make_executor(
            concurrency_limit=1,
            queue_limit=2,
        )

        release = asyncio.Event()
        analyzer = SlowAnalyzer(release=release)

        executor.submit(make_request("running", analyzer))
        await executor.start()

        try:
            await asyncio.wait_for(
                analyzer.started.wait(),
                timeout=1,
            )

            executor.submit(make_request("pending-1"))
            executor.submit(make_request("pending-2"))

            with pytest.raises(QueueFullError):
                executor.submit(make_request("rejected"))

            assert executor.running_count == 1
            assert executor.queue_size == 2
            assert len(repository) == 3
            assert repository.get("rejected") is None

        finally:
            release.set()
            await shutdown_executor(executor)

        assert_idle(executor)

    asyncio.run(scenario())


# ============================================================
# Выполнение заданий и обработка ошибок
# ============================================================


@pytest.mark.parametrize(
    "mode, expected_status",
    [
        ("success", JobStatus.SUCCEEDED),
        ("error", JobStatus.FAILED),
    ],
)
def test_execution(
    executor,
    make_request,
    mode,
    expected_status,
):
    async def scenario():
        request = make_request(
            analyzer=SlowAnalyzer(mode=mode),
        )

        job_id = request.job.job_id

        executor.submit(request)
        await executor.start()

        try:
            await join_executor(executor)

            job = assert_terminal(
                executor,
                job_id,
                expected_status,
            )

            assert job.started_at is not None
            assert job.created_at <= job.started_at
            assert job.started_at <= job.finished_at

            if expected_status == JobStatus.SUCCEEDED:
                report = executor.get_report(job_id)

                assert isinstance(report, AnalysisReport)
                assert report.submission_id == job.submission_id
                assert report.analyzer_id == job.analyzer_id
                assert executor.get_error(job_id) is None

            else:
                assert executor.get_report(job_id) is None
                assert executor.get_error(job_id) == (
                    "Ошибка медленного анализатора"
                )

            assert_idle(executor)

        finally:
            await shutdown_executor(executor)

    asyncio.run(scenario())


def test_failure_does_not_stop_other_jobs(
    make_executor,
    make_request,
):
    async def scenario():
        executor = make_executor(concurrency_limit=1)

        requests = [
            make_request("job-1", SlowAnalyzer()),
            make_request("job-2", SlowAnalyzer(mode="error")),
            make_request("job-3", SlowAnalyzer()),
        ]

        for request in requests:
            executor.submit(request)

        await executor.start()

        try:
            await join_executor(executor)

            statuses = [
                executor.get_job(request.job.job_id).status
                for request in requests
            ]

            assert statuses == [
                JobStatus.SUCCEEDED,
                JobStatus.FAILED,
                JobStatus.SUCCEEDED,
            ]

            assert_idle(executor)

        finally:
            await shutdown_executor(executor)

    asyncio.run(scenario())


def test_internal_timeout_error_is_failure(
    executor,
    make_request,
):
    async def scenario():
        executor.submit(
            make_request(analyzer=TimeoutErrorAnalyzer())
        )

        await executor.start()

        try:
            await join_executor(executor)

            assert_terminal(
                executor,
                "job-1",
                JobStatus.FAILED,
            )

            assert executor.get_error("job-1") == (
                "Внутренняя ошибка анализатора"
            )

            assert executor.get_report("job-1") is None

        finally:
            await shutdown_executor(executor)

    asyncio.run(scenario())


# ============================================================
# Тайм-ауты
# ============================================================


def test_timeout(make_executor, make_request):
    async def scenario():
        executor = make_executor(timeout=0.1)
        analyzer = SlowAnalyzer(mode="hang")

        executor.submit(make_request(analyzer=analyzer))
        await executor.start()

        try:
            await asyncio.wait_for(
                analyzer.started.wait(),
                timeout=1,
            )

            await join_executor(executor)

            job = assert_terminal(
                executor,
                "job-1",
                JobStatus.TIMED_OUT,
            )

            assert job.started_at is not None
            assert executor.get_report("job-1") is None
            assert "Превышено время выполнения" in (
                executor.get_error("job-1")
            )

            assert_idle(executor)

        finally:
            await shutdown_executor(executor)

    asyncio.run(scenario())


def test_timeout_does_not_stop_other_jobs(
    make_executor,
    make_request,
):
    async def scenario():
        executor = make_executor(
            concurrency_limit=1,
            timeout=0.1,
        )

        executor.submit(
            make_request("hanging", SlowAnalyzer(mode="hang"))
        )
        executor.submit(make_request("normal"))

        await executor.start()

        try:
            await join_executor(executor)

            assert_terminal(
                executor,
                "hanging",
                JobStatus.TIMED_OUT,
            )

            assert_terminal(
                executor,
                "normal",
                JobStatus.SUCCEEDED,
            )

            assert_idle(executor)

        finally:
            await shutdown_executor(executor)

    asyncio.run(scenario())


# ============================================================
# Отмена заданий
# ============================================================


def test_cancel_pending(executor, make_request):
    async def scenario():
        analyzer = SlowAnalyzer()

        executor.submit(make_request(analyzer=analyzer))

        assert executor.cancel("job-1") is True

        job = assert_terminal(
            executor,
            "job-1",
            JobStatus.CANCELLED,
        )

        assert job.started_at is None
        assert executor.cancel("job-1") is False

        await executor.start()

        try:
            await join_executor(executor)

            assert not analyzer.started.is_set()
            assert executor.get_report("job-1") is None
            assert_idle(executor)

        finally:
            await shutdown_executor(executor)

    asyncio.run(scenario())


@pytest.mark.parametrize("mode", ["success", "error", "hang"])
def test_cancel_running(
    make_executor,
    make_request,
    mode,
):
    async def scenario():
        executor = make_executor(concurrency_limit=1)

        release = asyncio.Event()

        analyzer = SlowAnalyzer(
            mode=mode,
            release=release,
        )

        executor.submit(make_request("cancelled", analyzer))
        executor.submit(make_request("next"))

        await executor.start()

        try:
            await asyncio.wait_for(
                analyzer.started.wait(),
                timeout=1,
            )

            assert executor.get_job("cancelled").status == (
                JobStatus.RUNNING
            )

            assert executor.cancel("cancelled") is True

            assert_terminal(
                executor,
                "cancelled",
                JobStatus.CANCELLED,
            )

            assert executor.cancel("cancelled") is False

            await join_executor(executor)

            assert executor.get_report("cancelled") is None

            assert_terminal(
                executor,
                "next",
                JobStatus.SUCCEEDED,
            )

            assert_idle(executor)

        finally:
            release.set()
            await shutdown_executor(executor)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "mode, expected_status",
    [
        ("success", JobStatus.SUCCEEDED),
        ("error", JobStatus.FAILED),
        ("hang", JobStatus.TIMED_OUT),
    ],
)
def test_cannot_cancel_terminal_job(
    make_executor,
    make_request,
    mode,
    expected_status,
):
    async def scenario():
        executor = make_executor(timeout=0.1)

        executor.submit(
            make_request(analyzer=SlowAnalyzer(mode=mode))
        )

        await executor.start()

        try:
            await join_executor(executor)

            before = assert_terminal(
                executor,
                "job-1",
                expected_status,
            )

            assert executor.cancel("job-1") is False
            assert executor.get_job("job-1") == before

        finally:
            await shutdown_executor(executor)

    asyncio.run(scenario())


# ============================================================
# Ограничение параллельности
# ============================================================


@pytest.mark.parametrize(
    "job_count, concurrency_limit",
    [
        (5, 1),
        (20, 3),
        (20, 5),
    ],
)
def test_concurrency_limit(
    make_executor,
    make_request,
    job_count,
    concurrency_limit,
):
    async def scenario():
        executor = make_executor(
            concurrency_limit=concurrency_limit,
            queue_limit=job_count,
            timeout=5,
        )

        analyzer = CountingAnalyzer(concurrency_limit)

        for i in range(job_count):
            executor.submit(
                make_request(f"job-{i}", analyzer)
            )

        await executor.start()

        try:
            await asyncio.wait_for(
                analyzer.limit_reached.wait(),
                timeout=2,
            )

            assert analyzer.active == concurrency_limit
            assert analyzer.started_count == concurrency_limit
            assert executor.running_count == concurrency_limit

            assert executor.queue_size == (
                job_count - concurrency_limit
            )

            analyzer.release.set()

            await join_executor(executor)

            assert analyzer.max_active == concurrency_limit
            assert analyzer.started_count == job_count
            assert analyzer.finished_count == job_count
            assert analyzer.active == 0

            for i in range(job_count):
                job_id = f"job-{i}"

                assert_terminal(
                    executor,
                    job_id,
                    JobStatus.SUCCEEDED,
                )

                assert isinstance(
                    executor.get_report(job_id),
                    AnalysisReport,
                )

            assert_idle(executor)

        finally:
            analyzer.release.set()
            await shutdown_executor(executor)

    asyncio.run(scenario())


# ============================================================
# Синхронные вычисления после отмены и тайм-аута
# ============================================================


@pytest.mark.parametrize(
    "termination, expected_status",
    [
        ("cancel", JobStatus.CANCELLED),
        ("timeout", JobStatus.TIMED_OUT),
    ],
)
def test_sync_computation_retains_worker(
    make_executor,
    make_request,
    termination,
    expected_status,
):
    async def scenario(pool):
        executor = make_executor(
            concurrency_limit=1,
            timeout=0.5 if termination == "timeout" else 5,
        )

        blocking = BlockingAnalyzer()
        adapter = AsyncAnalyzerAdapter(blocking, pool)
        next_analyzer = SlowAnalyzer()

        executor.submit(make_request("blocking", adapter))
        executor.submit(make_request("next", next_analyzer))

        await executor.start()

        try:
            started = await asyncio.to_thread(
                blocking.started.wait,
                2,
            )

            assert started

            if termination == "cancel":
                assert executor.cancel("blocking") is True

            await wait_for_status(
                executor,
                "blocking",
                expected_status,
            )

            # Статус уже терминальный,
            # но физическое вычисление ещё продолжается.
            assert not blocking.finished.is_set()
            assert executor.running_count == 1
            assert executor.queue_size == 1

            assert executor.get_job("next").status == (
                JobStatus.PENDING
            )

            assert not next_analyzer.started.is_set()
            assert executor.get_report("blocking") is None

            # Разрешаем синхронному вычислению завершиться.
            blocking.release.set()

            await join_executor(executor)

            assert blocking.finished.is_set()

            assert_terminal(
                executor,
                "blocking",
                expected_status,
            )

            assert_terminal(
                executor,
                "next",
                JobStatus.SUCCEEDED,
            )

            assert executor.get_report("blocking") is None
            assert_idle(executor)

        finally:
            blocking.release.set()
            await shutdown_executor(executor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        asyncio.run(scenario(pool))


# ============================================================
# Жизненный цикл исполнителя и shutdown
# ============================================================


def test_start_is_idempotent(
    executor,
    make_request,
):
    async def scenario():
        analyzer = CountingAnalyzer(limit=3)

        for i in range(6):
            executor.submit(
                make_request(f"job-{i}", analyzer)
            )

        await executor.start()
        await executor.start()

        try:
            await asyncio.wait_for(
                analyzer.limit_reached.wait(),
                timeout=1,
            )

            assert executor.running_count == 3

            analyzer.release.set()

            await join_executor(executor)

            assert analyzer.max_active == 3
            assert analyzer.finished_count == 6

        finally:
            analyzer.release.set()
            await shutdown_executor(executor)

    asyncio.run(scenario())


def test_shutdown_empty(executor):
    async def scenario():
        await executor.start()
        await shutdown_executor(executor)

        assert_idle(executor)

    asyncio.run(scenario())


def test_shutdown_without_start(executor, make_request):
    async def scenario():
        executor.submit(make_request())

        await shutdown_executor(executor)

        assert_terminal(
            executor,
            "job-1",
            JobStatus.SUCCEEDED,
        )

        assert_idle(executor)

    asyncio.run(scenario())


def test_shutdown_is_idempotent(executor):
    async def scenario():
        await executor.start()

        await shutdown_executor(executor)
        await shutdown_executor(executor)

        assert_idle(executor)

    asyncio.run(scenario())


def test_submit_after_shutdown(executor, make_request):
    async def scenario():
        await shutdown_executor(executor)

        with pytest.raises(RuntimeError):
            executor.submit(make_request())

        assert_idle(executor)

    asyncio.run(scenario())


def test_start_after_shutdown(executor):
    async def scenario():
        await shutdown_executor(executor)

        with pytest.raises(RuntimeError):
            await executor.start()

    asyncio.run(scenario())


def test_shutdown_drains_queue(
    make_executor,
    make_request,
):
    async def scenario():
        executor = make_executor(concurrency_limit=1)

        for i in range(5):
            executor.submit(make_request(f"job-{i}"))

        await executor.start()
        await shutdown_executor(executor)

        for i in range(5):
            assert_terminal(
                executor,
                f"job-{i}",
                JobStatus.SUCCEEDED,
            )

        assert_idle(executor)

    asyncio.run(scenario())


def test_shutdown_waits_for_sync_computation(
    make_executor,
    make_request,
):
    async def scenario(pool):
        executor = make_executor(
            concurrency_limit=1,
            timeout=5,
        )

        blocking = BlockingAnalyzer()
        adapter = AsyncAnalyzerAdapter(blocking, pool)

        executor.submit(make_request(analyzer=adapter))
        await executor.start()

        shutdown_task = None

        try:
            started = await asyncio.to_thread(
                blocking.started.wait,
                2,
            )

            assert started
            assert executor.cancel("job-1") is True

            shutdown_task = asyncio.create_task(
                executor.shutdown()
            )

            # Даём shutdown возможность начать выполнение.
            await asyncio.sleep(0)

            assert not shutdown_task.done()
            assert not blocking.finished.is_set()
            assert executor.running_count == 1

            blocking.release.set()

            await asyncio.wait_for(
                asyncio.shield(shutdown_task),
                timeout=3,
            )

            assert blocking.finished.is_set()

            assert_terminal(
                executor,
                "job-1",
                JobStatus.CANCELLED,
            )

            assert_idle(executor)

        finally:
            blocking.release.set()

            if shutdown_task is not None:
                await asyncio.wait_for(
                    asyncio.shield(shutdown_task),
                    timeout=5,
                )
            else:
                await shutdown_executor(executor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        asyncio.run(scenario(pool))


def test_shutdown_leaves_no_background_tasks(
    executor,
    make_request,
):
    async def scenario():
        baseline = asyncio.all_tasks()

        for i in range(5):
            executor.submit(make_request(f"job-{i}"))

        await executor.start()
        await shutdown_executor(executor)

        remaining = asyncio.all_tasks() - baseline

        assert not remaining
        assert_idle(executor)

    asyncio.run(scenario())
