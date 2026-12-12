
import asyncio

import pytest

from online_school.adapters.job_repository import (
    InMemoryJobRepository,
)
from online_school.adapters.repository import (
    InMemorySubmissionRepository,
)
from online_school.adapters.slow_analyzer import SlowAnalyzer
from online_school.domain.analysis import (
    AnalysisReport,
    analysis_config_hash,
)
from online_school.domain.hashing import submission_hash
from online_school.domain.job import JobStatus
from online_school.execution.executor import (
    JobExecutor,
    QueueFullError,
)
from online_school.execution.service import AnalysisJobService


# ==================== Фикстуры ====================


@pytest.fixture
def submission_repository(valid_submission):
    repository = InMemorySubmissionRepository()
    repository.add(valid_submission)
    return repository


@pytest.fixture
def job_repository():
    return InMemoryJobRepository()


@pytest.fixture
def make_service(
    submission_repository,
    job_repository,
    analysis_content,
):
    def factory(
        *,
        analyzer=None,
        assignments=None,
        concurrency_limit=3,
        queue_limit=20,
        timeout=2.0,
    ):
        if analyzer is None:
            analyzer = SlowAnalyzer()

        if assignments is None:
            assignment = analysis_content.assignment
            assignments = {
                assignment.assignment_id: assignment,
            }

        executor = JobExecutor(
            repository=job_repository,
            concurrency_limit=concurrency_limit,
            queue_limit=queue_limit,
            timeout=timeout,
        )

        service = AnalysisJobService(
            repository=submission_repository,
            executor=executor,
            assignments=assignments,
            analyzers={
                analyzer.analyzer_id: analyzer,
            },
        )

        return service, executor

    return factory


@pytest.fixture
def service(make_service):
    service, _ = make_service()
    return service


# ==================== Постановка задания ====================


def test_submit_analysis(
    service,
    valid_submission,
    job_repository,
):
    job = service.submit_analysis(
        valid_submission.submission_id,
        "slow",
    )

    assert job.status == JobStatus.PENDING
    assert job.attempt_no == 1
    assert job.started_at is None
    assert job.finished_at is None
    assert job_repository.get(job.job_id) == job
    assert service.get_job(job.job_id) == job
    assert service.get_report(job.job_id) is None
    assert service.get_error(job.job_id) is None


def test_job_metadata(
    service,
    valid_submission,
    analysis_content,
):
    job = service.submit_analysis(
        valid_submission.submission_id,
        "slow",
    )

    assert job.job_id
    assert job.submission_id == valid_submission.submission_id
    assert job.submission_hash == submission_hash(
        valid_submission
    )
    assert job.analyzer_id == "slow"

    assert job.config_hash == analysis_config_hash(
        analysis_content,
        "slow",
        "1.0",
    )


def test_repeated_submission(
    service,
    valid_submission,
    job_repository,
):
    first = service.submit_analysis(
        valid_submission.submission_id,
        "slow",
    )

    second = service.submit_analysis(
        valid_submission.submission_id,
        "slow",
    )

    assert first.job_id != second.job_id
    assert first.submission_id == second.submission_id
    assert first.submission_hash == second.submission_hash
    assert first.config_hash == second.config_hash
    assert len(job_repository) == 2


# ==================== Ошибки постановки ====================


@pytest.mark.parametrize(
    "case, message",
    [
        ("submission", "Сдача не найдена"),
        ("assignment", "Работа не найдена"),
        ("analyzer", "Анализатор не найден"),
    ],
)
def test_submit_invalid_request(
    case,
    message,
    make_service,
    valid_submission,
    job_repository,
):
    submission_id = valid_submission.submission_id
    analyzer_id = "slow"
    assignments = None

    if case == "submission":
        submission_id = "unknown-submission"

    elif case == "assignment":
        assignments = {}

    elif case == "analyzer":
        analyzer_id = "unknown-analyzer"

    service, executor = make_service(
        assignments=assignments,
    )

    with pytest.raises(KeyError, match=message):
        service.submit_analysis(
            submission_id,
            analyzer_id,
        )

    assert len(job_repository) == 0
    assert executor.queue_size == 0
    assert executor.running_count == 0


# ==================== Переполнение очереди ====================


@pytest.mark.parametrize("queue_limit", [1, 3, 20])
def test_queue_overflow(
    queue_limit,
    make_service,
    valid_submission,
    submission_repository,
    job_repository,
):
    service, executor = make_service(
        queue_limit=queue_limit,
    )

    for _ in range(queue_limit):
        service.submit_analysis(
            valid_submission.submission_id,
            "slow",
        )

    with pytest.raises(QueueFullError):
        service.submit_analysis(
            valid_submission.submission_id,
            "slow",
        )

    assert executor.queue_size == queue_limit
    assert len(job_repository) == queue_limit

    # Исходная сдача не удаляется и не изменяется.
    assert submission_repository.get(
        valid_submission.submission_id
    ) == valid_submission

    assert len(submission_repository) == 1


# ==================== Получение неизвестного задания ====================


def test_unknown_job(service):
    job_id = "unknown-job"

    assert service.get_job(job_id) is None
    assert service.get_report(job_id) is None
    assert service.get_error(job_id) is None
    assert service.cancel(job_id) is False


# ==================== Выполнение задания ====================


@pytest.mark.parametrize(
    "mode, expected_status",
    [
        ("success", JobStatus.SUCCEEDED),
        ("error", JobStatus.FAILED),
        ("hang", JobStatus.TIMED_OUT),
    ],
)
def test_execution_result(
    mode,
    expected_status,
    make_service,
    valid_submission,
):
    async def scenario():
        analyzer = SlowAnalyzer(mode=mode)

        service, executor = make_service(
            analyzer=analyzer,
            timeout=0.1 if mode == "hang" else 2.0,
        )

        job = service.submit_analysis(
            valid_submission.submission_id,
            analyzer.analyzer_id,
        )

        await executor.start()

        try:
            await asyncio.wait_for(
                executor.join(),
                timeout=5,
            )

            result = service.get_job(job.job_id)

            assert result is not None
            assert result.status == expected_status
            assert result.is_terminal
            assert result.started_at is not None
            assert result.finished_at is not None
            assert result.started_at <= result.finished_at

            report = service.get_report(job.job_id)
            error = service.get_error(job.job_id)

            if expected_status == JobStatus.SUCCEEDED:
                assert isinstance(report, AnalysisReport)
                assert report.submission_id == job.submission_id
                assert report.submission_hash == job.submission_hash
                assert report.config_hash == job.config_hash
                assert report.analyzer_id == job.analyzer_id
                assert report.assignment_id == valid_submission.assignment_id
                assert error is None

            else:
                assert report is None
                assert error

            if expected_status == JobStatus.FAILED:
                assert "Ошибка медленного анализатора" in error

            elif expected_status == JobStatus.TIMED_OUT:
                assert "Превышено время выполнения" in error

        finally:
            await asyncio.wait_for(
                executor.shutdown(),
                timeout=5,
            )

        assert executor.running_count == 0
        assert executor.queue_size == 0

    asyncio.run(scenario())


# ==================== Отмена задания ====================


def test_cancel_pending(
    make_service,
    valid_submission,
):
    async def scenario():
        analyzer = SlowAnalyzer()

        service, executor = make_service(
            analyzer=analyzer,
        )

        job = service.submit_analysis(
            valid_submission.submission_id,
            analyzer.analyzer_id,
        )

        assert service.cancel(job.job_id) is True

        result = service.get_job(job.job_id)

        assert result.status == JobStatus.CANCELLED
        assert result.started_at is None
        assert result.finished_at is not None

        assert service.cancel(job.job_id) is False

        await executor.start()

        try:
            await asyncio.wait_for(
                executor.join(),
                timeout=5,
            )

            assert not analyzer.started.is_set()

            assert (
                service.get_job(job.job_id).status
                == JobStatus.CANCELLED
            )

            assert service.get_report(job.job_id) is None

        finally:
            await asyncio.wait_for(
                executor.shutdown(),
                timeout=5,
            )

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "mode",
    ["success", "error", "hang"],
)
def test_cancel_running(
    mode,
    make_service,
    valid_submission,
):
    async def scenario():
        release = asyncio.Event()

        analyzer = SlowAnalyzer(
            mode=mode,
            release=release,
        )

        service, executor = make_service(
            analyzer=analyzer,
        )

        job = service.submit_analysis(
            valid_submission.submission_id,
            analyzer.analyzer_id,
        )

        await executor.start()

        try:
            await asyncio.wait_for(
                analyzer.started.wait(),
                timeout=2,
            )

            assert (
                service.get_job(job.job_id).status
                == JobStatus.RUNNING
            )

            assert service.cancel(job.job_id) is True

            await asyncio.wait_for(
                executor.join(),
                timeout=5,
            )

            result = service.get_job(job.job_id)

            assert result.status == JobStatus.CANCELLED
            assert result.started_at is not None
            assert result.finished_at is not None
            assert result.is_terminal

            assert service.get_report(job.job_id) is None
            assert service.get_error(job.job_id) is None
            assert service.cancel(job.job_id) is False

        finally:
            release.set()

            await asyncio.wait_for(
                executor.shutdown(),
                timeout=5,
            )

        assert executor.running_count == 0

    asyncio.run(scenario())


# ==================== Отмена завершённого задания ====================


def test_cancel_completed(
    make_service,
    valid_submission,
):
    async def scenario():
        service, executor = make_service()

        job = service.submit_analysis(
            valid_submission.submission_id,
            "slow",
        )

        await executor.start()

        try:
            await asyncio.wait_for(
                executor.join(),
                timeout=5,
            )

            completed_job = service.get_job(job.job_id)
            report = service.get_report(job.job_id)

            assert completed_job.status == JobStatus.SUCCEEDED
            assert report is not None

            assert service.cancel(job.job_id) is False

            assert service.get_job(job.job_id) == completed_job
            assert service.get_report(job.job_id) == report

        finally:
            await asyncio.wait_for(
                executor.shutdown(),
                timeout=5,
            )

    asyncio.run(scenario())
