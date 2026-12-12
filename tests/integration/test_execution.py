
import asyncio

import pytest

from online_school.app.build_execution import (
    ExecutionApplication,
    build_execution_application,
)
from online_school.domain.analysis import AnalysisReport
from online_school.domain.hashing import submission_hash
from online_school.domain.job import JobStatus
from online_school.execution.executor import QueueFullError


# ==================== Фикстуры ====================


@pytest.fixture
def make_application(analysis_content):
    def factory(**kwargs):
        return build_execution_application(
            assignments=[analysis_content.assignment],
            **kwargs,
        )

    return factory


# ==================== Сборка приложения ====================


def test_build_application(make_application):
    async def scenario():
        app = make_application()

        try:
            assert isinstance(app, ExecutionApplication)
            assert len(app.repository) == 0
            assert len(app.job_repository) == 0
            assert app.executor.queue_size == 0
            assert app.executor.running_count == 0

        finally:
            await app.shutdown()

    asyncio.run(scenario())


# ==================== Полный цикл анализа ====================


def test_full_analysis_cycle(
    make_application,
    valid_raw_data,
    valid_submission,
):
    async def scenario():
        app = make_application()

        try:
            acceptance = app.submission_service.accept(
                valid_raw_data
            )

            assert acceptance.status == "accepted"

            job = app.analysis_job_service.submit_analysis(
                acceptance.submission_id,
                "length",
            )

            assert job.status == JobStatus.PENDING

            await app.start()

            await asyncio.wait_for(
                app.executor.join(),
                timeout=5,
            )

            result = app.analysis_job_service.get_job(
                job.job_id
            )

            report = app.analysis_job_service.get_report(
                job.job_id
            )

            assert result is not None
            assert result.status == JobStatus.SUCCEEDED

            assert isinstance(report, AnalysisReport)
            assert report.submission_id == acceptance.submission_id
            assert report.submission_hash == submission_hash(
                valid_submission
            )

            assert report.config_hash == job.config_hash
            assert report.analyzer_id == "length"
            assert report.findings

            assert app.analysis_job_service.get_error(
                job.job_id
            ) is None

            assert len(app.repository) == 1
            assert len(app.job_repository) == 1

        finally:
            await app.shutdown()

    asyncio.run(scenario())


# ==================== Несколько заданий ====================


@pytest.mark.parametrize(
    "job_count, concurrency_limit",
    [
        (5, 1),
        (20, 3),
        (20, 5),
    ],
)
def test_multiple_jobs(
    job_count,
    concurrency_limit,
    make_application,
    valid_raw_data,
):
    async def scenario():
        app = make_application(
            concurrency_limit=concurrency_limit,
            queue_limit=job_count,
        )

        try:
            jobs = []

            for number in range(job_count):
                raw = {
                    **valid_raw_data,
                    "submission_id": f"sub-{number}",
                }

                acceptance = app.submission_service.accept(raw)

                job = app.analysis_job_service.submit_analysis(
                    acceptance.submission_id,
                    "length",
                )

                jobs.append(job)

            assert len(app.repository) == job_count
            assert len(app.job_repository) == job_count
            assert app.executor.queue_size == job_count

            await app.start()

            await asyncio.wait_for(
                app.executor.join(),
                timeout=10,
            )

            for job in jobs:
                result = app.analysis_job_service.get_job(
                    job.job_id
                )

                report = app.analysis_job_service.get_report(
                    job.job_id
                )

                assert result.status == JobStatus.SUCCEEDED
                assert isinstance(report, AnalysisReport)
                assert report.submission_id == job.submission_id
                assert report.submission_hash == job.submission_hash
                assert report.config_hash == job.config_hash

            assert app.executor.running_count == 0
            assert app.executor.queue_size == 0

        finally:
            await app.shutdown()

    asyncio.run(scenario())


# ==================== Переполнение очереди ====================


def test_overflow_preserves_submission(
    make_application,
    valid_raw_data,
):
    async def scenario():
        app = make_application(
            concurrency_limit=1,
            queue_limit=1,
        )

        try:
            first = app.submission_service.accept(
                {
                    **valid_raw_data,
                    "submission_id": "sub-first",
                }
            )

            second = app.submission_service.accept(
                {
                    **valid_raw_data,
                    "submission_id": "sub-second",
                }
            )

            app.analysis_job_service.submit_analysis(
                first.submission_id,
                "length",
            )

            with pytest.raises(QueueFullError):
                app.analysis_job_service.submit_analysis(
                    second.submission_id,
                    "length",
                )

            assert len(app.repository) == 2
            assert len(app.job_repository) == 1

            assert app.repository.get(
                second.submission_id
            ) is not None

            await app.start()

            await asyncio.wait_for(
                app.executor.join(),
                timeout=5,
            )

            # Повторная постановка после освобождения очереди.
            job = app.analysis_job_service.submit_analysis(
                second.submission_id,
                "length",
            )

            await asyncio.wait_for(
                app.executor.join(),
                timeout=5,
            )

            result = app.analysis_job_service.get_job(
                job.job_id
            )

            assert result.status == JobStatus.SUCCEEDED

            assert app.analysis_job_service.get_report(
                job.job_id
            ) is not None

            assert len(app.repository) == 2
            assert len(app.job_repository) == 2

        finally:
            await app.shutdown()

    asyncio.run(scenario())


# ==================== Отмена задания ====================


def test_cancel_pending_job(
    make_application,
    valid_raw_data,
):
    async def scenario():
        app = make_application()

        try:
            acceptance = app.submission_service.accept(
                valid_raw_data
            )

            job = app.analysis_job_service.submit_analysis(
                acceptance.submission_id,
                "length",
            )

            assert app.analysis_job_service.cancel(
                job.job_id
            ) is True

            await app.start()

            await asyncio.wait_for(
                app.executor.join(),
                timeout=5,
            )

            result = app.analysis_job_service.get_job(
                job.job_id
            )

            assert result.status == JobStatus.CANCELLED
            assert result.started_at is None
            assert result.finished_at is not None

            assert app.analysis_job_service.get_report(
                job.job_id
            ) is None

            assert len(app.repository) == 1

        finally:
            await app.shutdown()

    asyncio.run(scenario())


# ==================== Завершение приложения ====================


def test_shutdown_drains_queue(
    make_application,
    valid_raw_data,
):
    async def scenario():
        app = make_application()

        try:
            acceptance = app.submission_service.accept(
                valid_raw_data
            )

            jobs = [
                app.analysis_job_service.submit_analysis(
                    acceptance.submission_id,
                    "length",
                )
                for _ in range(5)
            ]

            await app.start()

        finally:
            await asyncio.wait_for(
                app.shutdown(),
                timeout=10,
            )

        for job in jobs:
            result = app.analysis_job_service.get_job(
                job.job_id
            )

            assert result.status == JobStatus.SUCCEEDED

            assert app.analysis_job_service.get_report(
                job.job_id
            ) is not None

        assert app.executor.running_count == 0
        assert app.executor.queue_size == 0

        current_task = asyncio.current_task()

        remaining_tasks = [
            task
            for task in asyncio.all_tasks()
            if task is not current_task
            and not task.done()
        ]

        assert not remaining_tasks

        with pytest.raises(RuntimeError):
            app.pool.submit(lambda: None)

        with pytest.raises(RuntimeError):
            app.analysis_job_service.submit_analysis(
                acceptance.submission_id,
                "length",
            )

    asyncio.run(scenario())
