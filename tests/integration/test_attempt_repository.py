import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import build_engine
from online_school.adapters.db.models import (
    analysis_jobs,
    execution_attempts,
    submissions,
)
from online_school.adapters.db.unit_of_work import transaction
from online_school.domain.analysis import make_report
from online_school.domain.attempt import (
    AttemptStatus,
    ExecutionAttempt,
)
from online_school.domain.job import AnalysisJob


@pytest.fixture
def database_config():
    config = DatabaseConfig.from_env()

    if config.database != "online_school_test":
        pytest.fail(
            "Тесты разрешены только на базе online_school_test"
        )

    return config


@pytest.fixture
def run_repository(
    database_config,
    valid_submission,
    analysis_content,
):
    def run(scenario):
        async def main():
            engine = build_engine(database_config)

            submission = replace(
                valid_submission,
                submission_id=str(uuid4()),
            )

            report = make_report(
                submission=submission,
                context=analysis_content,
                analyzer_id="length",
                version="1.0",
                findings=(),
                review_required=True,
            )

            job = AnalysisJob(
                job_id=str(uuid4()),
                submission_id=submission.submission_id,
                submission_hash=report.submission_hash,
                analyzer_id=report.analyzer_id,
                config_hash=report.config_hash,
            )

            try:
                async with engine.connect() as connection:
                    result = await connection.execute(
                        text("SELECT current_database()")
                    )
                    assert result.scalar_one() == (
                        "online_school_test"
                    )

                try:
                    async with transaction(engine) as uow:
                        await uow.submissions.add(submission)

                        await uow.jobs.add(
                            job,
                            idempotency_key=str(uuid4()),
                            analyzer_version="1.0",
                            context=analysis_content,
                        )

                    await scenario(engine, job)

                finally:
                    async with engine.begin() as connection:
                        await connection.execute(
                            execution_attempts.delete().where(
                                execution_attempts.c.job_id
                                == job.job_id
                            )
                        )

                        await connection.execute(
                            analysis_jobs.delete().where(
                                analysis_jobs.c.job_id
                                == job.job_id
                            )
                        )

                        await connection.execute(
                            submissions.delete().where(
                                submissions.c.submission_id
                                == submission.submission_id
                            )
                        )

            finally:
                await engine.dispose()

        asyncio.run(main())

    return run


def test_add_and_get(run_repository):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(attempt)

        async with transaction(engine) as uow:
            saved = await uow.attempts.get(
                attempt.attempt_id
            )

            assert saved == attempt
            assert saved.status == AttemptStatus.RUNNING
            assert saved.finished_at is None
            assert saved.duration_ms is None

    run_repository(scenario)


def test_get_unknown_attempt(run_repository):
    async def scenario(engine, job):
        async with transaction(engine) as uow:
            assert await uow.attempts.get(
                str(uuid4())
            ) is None

    run_repository(scenario)


def test_empty_history(run_repository):
    async def scenario(engine, job):
        async with transaction(engine) as uow:
            assert await uow.attempts.get_by_job_id(
                job.job_id
            ) == []

    run_repository(scenario)


def test_duplicate_attempt_id(run_repository):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(attempt)

        duplicate = replace(
            attempt,
            attempt_no=2,
        )

        with pytest.raises(IntegrityError):
            async with transaction(engine) as uow:
                await uow.attempts.add(duplicate)

    run_repository(scenario)


def test_duplicate_attempt_number(run_repository):
    async def scenario(engine, job):
        async with transaction(engine) as uow:
            await uow.attempts.add(
                ExecutionAttempt(
                    job_id=job.job_id,
                    attempt_no=1,
                )
            )

        with pytest.raises(IntegrityError):
            async with transaction(engine) as uow:
                await uow.attempts.add(
                    ExecutionAttempt(
                        job_id=job.job_id,
                        attempt_no=1,
                    )
                )

    run_repository(scenario)


def test_attempt_requires_existing_job(run_repository):
    async def scenario(engine, job):
        with pytest.raises(IntegrityError):
            async with transaction(engine) as uow:
                await uow.attempts.add(
                    ExecutionAttempt(
                        job_id=str(uuid4()),
                        attempt_no=1,
                    )
                )

    run_repository(scenario)


@pytest.mark.parametrize(
    "status",
    [
        AttemptStatus.SUCCEEDED,
        AttemptStatus.FAILED,
        AttemptStatus.TIMED_OUT,
        AttemptStatus.CANCELLED,
        AttemptStatus.INTERRUPTED,
    ],
)
def test_finish_attempt(run_repository, status):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(attempt)

        async with transaction(engine) as uow:
            finished = await uow.attempts.finish(
                attempt.attempt_id,
                status,
            )

            assert finished.status == status
            assert finished.finished_at is not None
            assert finished.duration_ms >= 0
            assert finished.started_at == attempt.started_at

        async with transaction(engine) as uow:
            saved = await uow.attempts.get(
                attempt.attempt_id
            )

            assert saved == finished

    run_repository(scenario)


def test_error_code_is_saved(run_repository):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(attempt)

            await uow.attempts.finish(
                attempt.attempt_id,
                AttemptStatus.FAILED,
                error_code="TRANSIENT_ERROR",
            )

        async with transaction(engine) as uow:
            saved = await uow.attempts.get(
                attempt.attempt_id
            )

            assert saved.error_code == "TRANSIENT_ERROR"

    run_repository(scenario)


def test_finished_attempt_cannot_be_changed(run_repository):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(attempt)

            original = await uow.attempts.finish(
                attempt.attempt_id,
                AttemptStatus.FAILED,
                error_code="ORIGINAL_ERROR",
            )

        with pytest.raises(RuntimeError):
            async with transaction(engine) as uow:
                await uow.attempts.finish(
                    attempt.attempt_id,
                    AttemptStatus.SUCCEEDED,
                )

        async with transaction(engine) as uow:
            assert await uow.attempts.get(
                attempt.attempt_id
            ) == original

    run_repository(scenario)


def test_finish_unknown_attempt(run_repository):
    async def scenario(engine, job):
        with pytest.raises(RuntimeError):
            async with transaction(engine) as uow:
                await uow.attempts.finish(
                    str(uuid4()),
                    AttemptStatus.FAILED,
                )

    run_repository(scenario)


def test_finish_rejects_running_status(run_repository):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(attempt)

            with pytest.raises(ValueError):
                await uow.attempts.finish(
                    attempt.attempt_id,
                    AttemptStatus.RUNNING,
                )

            assert await uow.attempts.get(
                attempt.attempt_id
            ) == attempt

    run_repository(scenario)


@pytest.mark.parametrize(
    "status",
    [
        AttemptStatus.SUCCEEDED,
        AttemptStatus.FAILED,
        AttemptStatus.TIMED_OUT,
        AttemptStatus.CANCELLED,
        AttemptStatus.INTERRUPTED,
    ],
)
def test_add_rejects_terminal_status(
    run_repository,
    status,
):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
            status=status,
        )

        async with transaction(engine) as uow:
            with pytest.raises(ValueError):
                await uow.attempts.add(attempt)

    run_repository(scenario)


@pytest.mark.parametrize("count", [0, 1, 3, 20])
def test_next_attempt_number(run_repository, count):
    async def scenario(engine, job):
        async with transaction(engine) as uow:
            for number in range(1, count + 1):
                attempt = ExecutionAttempt(
                    job_id=job.job_id,
                    attempt_no=number,
                )

                await uow.attempts.add(attempt)

                await uow.attempts.finish(
                    attempt.attempt_id,
                    AttemptStatus.FAILED,
                )

            assert await uow.attempts.next_attempt_no(
                job.job_id
            ) == count + 1

    run_repository(scenario)


@pytest.mark.parametrize("count", [1, 3, 20])
def test_attempt_history_is_preserved(
    run_repository,
    count,
):
    async def scenario(engine, job):
        expected = []

        async with transaction(engine) as uow:
            for number in range(1, count + 1):
                attempt = ExecutionAttempt(
                    job_id=job.job_id,
                    attempt_no=number,
                )

                await uow.attempts.add(attempt)

                status = (
                    AttemptStatus.SUCCEEDED
                    if number == count
                    else AttemptStatus.FAILED
                )

                finished = await uow.attempts.finish(
                    attempt.attempt_id,
                    status,
                )

                expected.append(finished)

        async with transaction(engine) as uow:
            history = await uow.attempts.get_by_job_id(
                job.job_id
            )

            assert history == expected
            assert len(history) == count

    run_repository(scenario)


def test_get_running_attempts(run_repository):
    async def scenario(engine, job):
        first = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        second = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=2,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(first)

            await uow.attempts.finish(
                first.attempt_id,
                AttemptStatus.FAILED,
            )

            await uow.attempts.add(second)

        async with transaction(engine) as uow:
            running = await uow.attempts.get_running()

            own_attempts = [
                attempt
                for attempt in running
                if attempt.job_id == job.job_id
            ]

            assert own_attempts == [second]

    run_repository(scenario)


def test_add_transaction_rollback(run_repository):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        with pytest.raises(RuntimeError):
            async with transaction(engine) as uow:
                await uow.attempts.add(attempt)

                raise RuntimeError("Rollback")

        async with transaction(engine) as uow:
            assert await uow.attempts.get(
                attempt.attempt_id
            ) is None

    run_repository(scenario)


def test_finish_transaction_rollback(run_repository):
    async def scenario(engine, job):
        attempt = ExecutionAttempt(
            job_id=job.job_id,
            attempt_no=1,
        )

        async with transaction(engine) as uow:
            await uow.attempts.add(attempt)

        with pytest.raises(RuntimeError):
            async with transaction(engine) as uow:
                await uow.attempts.finish(
                    attempt.attempt_id,
                    AttemptStatus.SUCCEEDED,
                )

                raise RuntimeError("Rollback")

        async with transaction(engine) as uow:
            assert await uow.attempts.get(
                attempt.attempt_id
            ) == attempt

    run_repository(scenario)
