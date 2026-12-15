import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text

from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import build_engine
from online_school.adapters.db.models import (
    submissions,
    analysis_jobs,
    analysis_reports,
)
from online_school.adapters.db.unit_of_work import transaction
from online_school.domain.analysis import make_report
from online_school.domain.job import JobStatus
from online_school.execution.errors import TransientError
from online_school.execution.retry import RetryPolicy
from online_school.execution.executor import QueueFullError
from online_school.execution.idempotency import IdempotencyConflictError
from online_school.execution.persistent_executor import PersistentJobExecutor


class ControlledAnalyzer:
    analyzer_id = "controlled"
    analyzer_version = "1.0"

    def __init__(self, mode="success"):
        self.mode = mode
        self.release = asyncio.Event()
        self.started = asyncio.Event()
        self.active = 0
        self.max_active = 0
        self.started_count = 0
        self.condition = asyncio.Condition()

    async def wait_started(self, count):
        async with self.condition:
            await asyncio.wait_for(
                self.condition.wait_for(
                    lambda: self.started_count >= count
                ),
                timeout=10,
            )

    async def analyze(self, submission, context):
        self.active += 1
        self.max_active = max(self.max_active, self.active)

        async with self.condition:
            self.started_count += 1
            self.started.set()
            self.condition.notify_all()

        try:
            if self.mode == "error":
                raise RuntimeError("Test analyzer error")

            if self.mode == "transient" or (
                self.mode == "transient_once"
                and self.started_count == 1
            ):
                raise TransientError("Temporary failure")

            await self.release.wait()

            return make_report(
                submission=submission,
                context=context,
                analyzer_id=self.analyzer_id,
                version=self.analyzer_version,
                findings=(),
            )
        finally:
            self.active -= 1


@pytest.fixture
def database_config():
    config = DatabaseConfig.from_env()

    if config.database != "online_school_test":
        pytest.fail("Разрешена только тестовая база данных")

    return config


@pytest.fixture
def run_executor(
    database_config,
    valid_submission,
    analysis_content,
):
    def run(
        scenario,
        *,
        concurrency_limit=3,
        queue_limit=20,
        timeout=10.0,
        retry_policy=None,
    ):
        async def main():
            engine = build_engine(database_config)

            submission = replace(
                valid_submission,
                submission_id=str(uuid4()),
            )

            executor = PersistentJobExecutor(
                engine,
                concurrency_limit=concurrency_limit,
                queue_limit=queue_limit,
                timeout=timeout,
                retry_policy=retry_policy,
            )

            try:
                async with engine.connect() as connection:
                    database = await connection.scalar(
                        text("SELECT current_database()")
                    )

                assert database == "online_school_test"

                async with transaction(engine) as uow:
                    await uow.submissions.add(submission)

                await executor.start()

                async def submit(analyzer, key=None):
                    return await executor.submit(
                        submission=submission,
                        context=analysis_content,
                        analyzer=analyzer,
                        idempotency_key=key or str(uuid4()),
                    )

                await scenario(executor, submit)

            finally:
                try:
                    await executor.shutdown()
                finally:
                    try:
                        async with engine.begin() as connection:
                            job_ids = select(
                                analysis_jobs.c.job_id
                            ).where(
                                analysis_jobs.c.submission_id
                                == submission.submission_id
                            )

                            await connection.execute(
                                delete(analysis_reports).where(
                                    analysis_reports.c.job_id.in_(
                                        job_ids
                                    )
                                )
                            )

                            await connection.execute(
                                delete(analysis_jobs).where(
                                    analysis_jobs.c.submission_id
                                    == submission.submission_id
                                )
                            )

                            await connection.execute(
                                delete(submissions).where(
                                    submissions.c.submission_id
                                    == submission.submission_id
                                )
                            )
                    finally:
                        await engine.dispose()

        asyncio.run(main())

    return run


def test_successful_execution(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()
        analyzer.release.set()

        result = await submit(analyzer)

        await executor.join()

        job = await executor.get_job(result.job.job_id)
        report = await executor.get_report(job.job_id)

        assert result.created
        assert job.status == JobStatus.SUCCEEDED, (
            await executor.get_error(job.job_id)
        )
        assert report is not None
        assert report.submission_id == job.submission_id
        assert report.submission_hash == job.submission_hash
        assert report.config_hash == job.config_hash

    run_executor(scenario)


def test_twenty_jobs_concurrency_limit(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()
        results = []

        try:
            for _ in range(20):
                results.append(await submit(analyzer))

            await analyzer.wait_started(3)

            assert analyzer.active == 3
            assert analyzer.max_active == 3
        finally:
            analyzer.release.set()

        await executor.join()

        assert analyzer.max_active == 3
        assert analyzer.started_count == 20

        for result in results:
            job = await executor.get_job(result.job.job_id)

            assert job.status == JobStatus.SUCCEEDED
            assert await executor.get_report(job.job_id) is not None

    run_executor(scenario, concurrency_limit=3)


def test_queue_overflow(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()

        try:
            first = await submit(analyzer)
            await analyzer.wait_started(1)

            second = await submit(analyzer)

            with pytest.raises(QueueFullError):
                await submit(analyzer)

            assert executor.queue_size == 1
        finally:
            analyzer.release.set()

        await executor.join()

        for result in (first, second):
            job = await executor.get_job(result.job.job_id)

            assert job.status == JobStatus.SUCCEEDED

    run_executor(
        scenario,
        concurrency_limit=1,
        queue_limit=1,
    )


def test_cancel_pending_job(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()

        try:
            await submit(analyzer)
            await analyzer.wait_started(1)

            result = await submit(analyzer)
            job_id = result.job.job_id

            assert await executor.cancel(job_id)

            job = await executor.get_job(job_id)

            assert job.status == JobStatus.CANCELLED
        finally:
            analyzer.release.set()

        await executor.join()

        assert analyzer.started_count == 1
        assert await executor.get_report(job_id) is None

    run_executor(scenario, concurrency_limit=1)


def test_cancel_running_job(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()

        try:
            result = await submit(analyzer)
            job_id = result.job.job_id

            await analyzer.wait_started(1)

            assert await executor.cancel(job_id)
        finally:
            analyzer.release.set()

        await executor.join()

        job = await executor.get_job(job_id)

        assert job.status == JobStatus.CANCELLED
        assert await executor.get_report(job_id) is None
        assert analyzer.active == 0

    run_executor(scenario)


def test_execution_timeout(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()

        result = await submit(analyzer)

        await executor.join()

        job = await executor.get_job(result.job.job_id)

        assert job.status == JobStatus.TIMED_OUT
        assert await executor.get_error(job.job_id)
        assert await executor.get_report(job.job_id) is None
        assert analyzer.active == 0

    run_executor(scenario, timeout=0.2)


def test_analyzer_error(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer(mode="error")

        result = await submit(analyzer)

        await executor.join()

        job = await executor.get_job(result.job.job_id)

        assert job.status == JobStatus.FAILED
        assert await executor.get_error(
            job.job_id
        ) == "PERMANENT_ERROR"

        assert await executor.get_report(job.job_id) is None
        assert analyzer.started_count == 1

    run_executor(scenario)


def test_idempotent_submission(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()
        analyzer.release.set()

        key = str(uuid4())

        first = await submit(analyzer, key)
        second = await submit(analyzer, key)

        await executor.join()

        assert first.created
        assert not second.created
        assert first.job.job_id == second.job.job_id
        assert analyzer.started_count == 1

    run_executor(scenario)


def test_idempotency_conflict(run_executor):
    async def scenario(executor, submit):
        first_analyzer = ControlledAnalyzer()
        second_analyzer = ControlledAnalyzer()

        first_analyzer.release.set()
        second_analyzer.release.set()

        second_analyzer.analyzer_version = "2.0"

        key = str(uuid4())

        await submit(first_analyzer, key)

        with pytest.raises(IdempotencyConflictError):
            await submit(second_analyzer, key)

        await executor.join()

        assert second_analyzer.started_count == 0

    run_executor(scenario)


def test_retry_after_failure(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer(mode="error")

        first = await submit(analyzer)

        await executor.join()

        analyzer.mode = "success"
        analyzer.release.set()

        second = await submit(analyzer)

        await executor.join()

        first_job = await executor.get_job(first.job.job_id)
        second_job = await executor.get_job(second.job.job_id)

        assert first_job.status == JobStatus.FAILED
        assert second_job.status == JobStatus.SUCCEEDED

        assert first_job.attempt_no == 1
        assert second_job.attempt_no == 2
        assert first_job.job_id != second_job.job_id

    run_executor(scenario)


def test_cannot_cancel_completed_job(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer()
        analyzer.release.set()

        result = await submit(analyzer)

        await executor.join()

        assert not await executor.cancel(result.job.job_id)

        job = await executor.get_job(result.job.job_id)

        assert job.status == JobStatus.SUCCEEDED

    run_executor(scenario)


def test_transient_retry_success(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer(mode="transient_once")
        analyzer.release.set()

        result = await submit(analyzer)

        await executor.join()

        job = await executor.get_job(result.job.job_id)
        report = await executor.get_report(job.job_id)

        assert job.status == JobStatus.SUCCEEDED
        assert analyzer.started_count == 2
        assert analyzer.active == 0
        assert report is not None

    run_executor(
        scenario,
        retry_policy=RetryPolicy(
            max_attempts=3,
            base_delay=0.01,
            max_delay=0.02,
            jitter=0.0,
        ),
    )


def test_retry_exhausted(run_executor):
    async def scenario(executor, submit):
        analyzer = ControlledAnalyzer(mode="transient")
        analyzer.release.set()

        result = await submit(analyzer)

        await executor.join()

        job = await executor.get_job(result.job.job_id)

        assert job.status == JobStatus.FAILED
        assert analyzer.started_count == 3
        assert analyzer.active == 0
        assert await executor.get_error(
            job.job_id
        ) == "TRANSIENT_ERROR"
        assert await executor.get_report(job.job_id) is None

    run_executor(
        scenario,
        retry_policy=RetryPolicy(
            max_attempts=3,
            base_delay=0.01,
            max_delay=0.02,
            jitter=0.0,
        ),
    )
