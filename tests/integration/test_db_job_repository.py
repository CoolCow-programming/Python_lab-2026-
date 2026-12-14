import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import build_engine
from online_school.adapters.db.job_repository import (
    PostgreSQLJobRepository,
)
from online_school.adapters.db.submission_repository import (
    PostgreSQLSubmissionRepository,
)
from online_school.domain.analysis import analysis_config_hash
from online_school.domain.hashing import submission_hash
from online_school.domain.job import AnalysisJob, JobStatus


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

            try:
                async with engine.connect() as connection:
                    transaction = await connection.begin()

                    try:
                        submission = replace(
                            valid_submission,
                            submission_id=str(uuid4()),
                        )

                        submission_repository = (
                            PostgreSQLSubmissionRepository(
                                connection
                            )
                        )

                        await submission_repository.add(
                            submission
                        )

                        repository = PostgreSQLJobRepository(
                            connection
                        )

                        def make_job(**kwargs):
                            values = {
                                "job_id": str(uuid4()),
                                "submission_id": (
                                    submission.submission_id
                                ),
                                "submission_hash": (
                                    submission_hash(submission)
                                ),
                                "analyzer_id": "length",
                                "config_hash": (
                                    analysis_config_hash(
                                        analysis_content,
                                        "length",
                                        "1.0",
                                    )
                                ),
                            }

                            values.update(kwargs)

                            return AnalysisJob(**values)

                        async def add_job(
                            job,
                            idempotency_key=None,
                        ):
                            await repository.add(
                                job,
                                idempotency_key=(
                                    idempotency_key
                                    or str(uuid4())
                                ),
                                analyzer_version="1.0",
                                context=analysis_content,
                            )

                        await scenario(
                            repository,
                            make_job,
                            add_job,
                            connection,
                        )
                    finally:
                        if transaction.is_active:
                            await transaction.rollback()
            finally:
                await engine.dispose()

        asyncio.run(main())

    return run


def test_add_and_get(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        assert await repo.get(job.job_id) == job

    run_repository(scenario)


def test_get_unknown_job(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        assert await repo.get(str(uuid4())) is None

    run_repository(scenario)


def test_get_by_idempotency_key(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()
        key = str(uuid4())

        await add_job(job, key)

        assert await repo.get_by_idempotency_key(key) == job

    run_repository(scenario)


def test_unknown_idempotency_key(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        assert await repo.get_by_idempotency_key(
            str(uuid4())
        ) is None

    run_repository(scenario)


def test_duplicate_job_id(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await add_job(job)

        assert await repo.get(job.job_id) == job

    run_repository(scenario)


def test_duplicate_idempotency_key(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        first = make_job(attempt_no=1)
        second = make_job(attempt_no=2)

        key = str(uuid4())

        await add_job(first, key)

        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await add_job(second, key)

        assert await repo.get_by_idempotency_key(key) == first
        assert await repo.get(second.job_id) is None

    run_repository(scenario)


def test_duplicate_attempt_no(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        first = make_job(attempt_no=1)
        second = make_job(attempt_no=1)

        await add_job(first)

        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await add_job(second)

        assert await repo.get(second.job_id) is None

    run_repository(scenario)


def test_update_running(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        running = job.transition(JobStatus.RUNNING)

        await repo.update(running)

        saved = await repo.get(job.job_id)

        assert saved == running
        assert saved.started_at is not None
        assert saved.finished_at is None

    run_repository(scenario)


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.SUCCEEDED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
        JobStatus.TIMED_OUT,
    ],
)
def test_terminal_status(run_repository, status):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        running = job.transition(JobStatus.RUNNING)
        await repo.update(running)

        finished = running.transition(status)
        await repo.update(finished)

        saved = await repo.get(job.job_id)

        assert saved == finished
        assert saved.is_terminal
        assert saved.finished_at is not None

    run_repository(scenario)


def test_cancel_pending_job(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        cancelled = job.transition(JobStatus.CANCELLED)

        await repo.update(cancelled)

        saved = await repo.get(job.job_id)

        assert saved == cancelled
        assert saved.started_at is None
        assert saved.finished_at is not None

    run_repository(scenario)


def test_invalid_transition(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        invalid = replace(
            job,
            status=JobStatus.SUCCEEDED,
        )

        with pytest.raises(ValueError):
            await repo.update(invalid)

        assert await repo.get(job.job_id) == job

    run_repository(scenario)


def test_terminal_job_cannot_be_updated(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        cancelled = job.transition(JobStatus.CANCELLED)
        await repo.update(cancelled)

        invalid = replace(
            cancelled,
            status=JobStatus.RUNNING,
        )

        with pytest.raises(ValueError):
            await repo.update(invalid)

        assert await repo.get(job.job_id) == cancelled

    run_repository(scenario)


def test_update_unknown_job(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job().transition(JobStatus.RUNNING)

        with pytest.raises(KeyError):
            await repo.update(job)

    run_repository(scenario)


def test_error_is_saved(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        running = job.transition(JobStatus.RUNNING)
        await repo.update(running)

        failed = running.transition(JobStatus.FAILED)

        await repo.update(
            failed,
            error="Ошибка анализатора",
        )

        assert await repo.get(job.job_id) == failed

        assert await repo.get_error(job.job_id) == (
            "Ошибка анализатора"
        )

    run_repository(scenario)


def test_context_is_saved(run_repository, analysis_content):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        assert await repo.get_context(
            job.job_id
        ) == analysis_content

    run_repository(scenario)


def test_analyzer_version_is_saved(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        job = make_job()

        await add_job(job)

        assert await repo.get_analyzer_version(
            job.job_id
        ) == "1.0"

    run_repository(scenario)


def test_get_unfinished_jobs(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        pending = make_job(attempt_no=1)
        running = make_job(attempt_no=2)
        cancelled = make_job(attempt_no=3)

        await add_job(pending)
        await add_job(running)
        await add_job(cancelled)

        running = running.transition(JobStatus.RUNNING)
        await repo.update(running)

        cancelled = cancelled.transition(JobStatus.CANCELLED)
        await repo.update(cancelled)

        unfinished = await repo.get_unfinished()

        ids = {job.job_id for job in unfinished}

        assert pending.job_id in ids
        assert running.job_id in ids
        assert cancelled.job_id not in ids

        assert all(
            job.status in {
                JobStatus.PENDING,
                JobStatus.RUNNING,
            }
            for job in unfinished
        )

    run_repository(scenario)


@pytest.mark.parametrize("amount", [0, 1, 3, 20])
def test_next_attempt_no(run_repository, amount):
    async def scenario(repo, make_job, add_job, connection):
        example = make_job()

        for number in range(1, amount + 1):
            await add_job(
                make_job(attempt_no=number)
            )

        next_number = await repo.next_attempt_no(
            example.submission_id,
            example.analyzer_id,
            example.config_hash,
        )

        assert next_number == amount + 1

    run_repository(scenario)


def test_attempt_history_is_preserved(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        first = make_job(attempt_no=1)

        await add_job(first)

        running = first.transition(JobStatus.RUNNING)
        await repo.update(running)

        failed = running.transition(JobStatus.FAILED)
        await repo.update(failed, error="Ошибка")

        second = make_job(attempt_no=2)
        await add_job(second)

        assert await repo.get(first.job_id) == failed
        assert await repo.get(second.job_id) == second

    run_repository(scenario)


@pytest.mark.parametrize("amount", [1, 3, 20])
def test_count_jobs(run_repository, amount):
    async def scenario(repo, make_job, add_job, connection):
        initial_count = await repo.count()

        for number in range(1, amount + 1):
            await add_job(
                make_job(attempt_no=number)
            )

        assert await repo.count() == initial_count + amount

    run_repository(scenario)


def test_get_all_jobs(run_repository):
    async def scenario(repo, make_job, add_job, connection):
        jobs = [
            make_job(attempt_no=number)
            for number in range(1, 4)
        ]

        for job in jobs:
            await add_job(job)

        saved = await repo.all()

        assert isinstance(saved, tuple)

        for job in jobs:
            assert job in saved

    run_repository(scenario)