import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import build_engine
from online_school.adapters.db.models import (
    submissions,
    analysis_jobs,
)
from online_school.adapters.db.unit_of_work import transaction
from online_school.domain.job import JobStatus
from online_school.execution.completion import JobCompletionService
from online_school.execution.idempotency import (
    IdempotencyConflictError,
)
from online_school.execution.submission_service import (
    JobSubmissionService,
)


@pytest.fixture
def database_config():
    config = DatabaseConfig.from_env()

    if config.database != "online_school_test":
        pytest.fail(
            "Тесты разрешены только на базе online_school_test"
        )

    return config


@pytest.fixture
def run_service(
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

            another_submission = replace(
                valid_submission,
                submission_id=str(uuid4()),
                text="Another submission",
            )

            submission_ids = (
                submission.submission_id,
                another_submission.submission_id,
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
                        await uow.submissions.add(
                            another_submission
                        )

                    service = JobSubmissionService(engine)

                    async def submit(**kwargs):
                        values = {
                            "submission_id": (
                                submission.submission_id
                            ),
                            "analyzer_id": "length",
                            "analyzer_version": "1.0",
                            "context": analysis_content,
                            "idempotency_key": str(uuid4()),
                        }

                        values.update(kwargs)

                        return await service.submit(**values)

                    await scenario(
                        engine,
                        service,
                        submit,
                        submission,
                        another_submission,
                    )

                finally:
                    async with engine.begin() as connection:
                        await connection.execute(
                            analysis_jobs.delete().where(
                                analysis_jobs.c.submission_id.in_(
                                    submission_ids
                                )
                            )
                        )

                        await connection.execute(
                            submissions.delete().where(
                                submissions.c.submission_id.in_(
                                    submission_ids
                                )
                            )
                        )
            finally:
                await engine.dispose()

        asyncio.run(main())

    return run


def test_new_key_creates_job(run_service):
    async def scenario(engine, service, submit, first, second):
        result = await submit()

        assert result.created is True
        assert result.job.status == JobStatus.PENDING
        assert result.job.attempt_no == 1
        assert result.job.submission_id == first.submission_id

        async with transaction(engine) as uow:
            assert await uow.jobs.get(
                result.job.job_id
            ) == result.job

    run_service(scenario)


@pytest.mark.parametrize("amount", [2, 3, 20])
def test_same_key_returns_same_job(run_service, amount):
    async def scenario(engine, service, submit, first, second):
        key = str(uuid4())

        async with transaction(engine) as uow:
            initial_count = await uow.jobs.count()

        original = await submit(idempotency_key=key)

        assert original.created is True

        for _ in range(amount - 1):
            repeated = await submit(idempotency_key=key)

            assert repeated.created is False
            assert repeated.job == original.job

        async with transaction(engine) as uow:
            assert await uow.jobs.count() == initial_count + 1

    run_service(scenario)


@pytest.mark.parametrize(
    "field,value",
    [
        ("analyzer_id", "template"),
        ("analyzer_version", "2.0"),
    ],
)
def test_same_key_different_parameters(
    run_service,
    field,
    value,
):
    async def scenario(engine, service, submit, first, second):
        key = str(uuid4())

        original = await submit(idempotency_key=key)

        with pytest.raises(IdempotencyConflictError):
            await submit(
                idempotency_key=key,
                **{field: value},
            )

        async with transaction(engine) as uow:
            assert await uow.jobs.get_by_idempotency_key(
                key
            ) == original.job

    run_service(scenario)


def test_same_key_different_submission(run_service):
    async def scenario(engine, service, submit, first, second):
        key = str(uuid4())

        original = await submit(idempotency_key=key)

        with pytest.raises(IdempotencyConflictError):
            await submit(
                submission_id=second.submission_id,
                idempotency_key=key,
            )

        async with transaction(engine) as uow:
            assert await uow.jobs.get_by_idempotency_key(
                key
            ) == original.job

    run_service(scenario)


@pytest.mark.parametrize("key", ["", " ", "\t", "\n"])
def test_empty_key_is_rejected(run_service, key):
    async def scenario(engine, service, submit, first, second):
        with pytest.raises(ValueError):
            await submit(idempotency_key=key)

    run_service(scenario)


def test_unknown_submission(run_service):
    async def scenario(engine, service, submit, first, second):
        with pytest.raises(KeyError):
            await submit(submission_id=str(uuid4()))

    run_service(scenario)


def test_context_mismatch(run_service, analysis_content):
    async def scenario(engine, service, submit, first, second):
        assignment = replace(
            analysis_content.assignment,
            assignment_id=str(uuid4()),
        )

        invalid_context = replace(
            analysis_content,
            assignment=assignment,
        )

        with pytest.raises(ValueError):
            await submit(context=invalid_context)

    run_service(scenario)


def test_different_keys_create_different_jobs(run_service):
    async def scenario(engine, service, submit, first, second):
        original = await submit()
        repeated = await submit()

        assert original.created is True
        assert repeated.created is True

        assert original.job.job_id != repeated.job.job_id

        assert original.job.attempt_no == 1
        assert repeated.job.attempt_no == 2

    run_service(scenario)


def test_failed_job_same_key(run_service):
    async def scenario(engine, service, submit, first, second):
        key = str(uuid4())

        original = await submit(idempotency_key=key)

        running = original.job.transition(JobStatus.RUNNING)

        async with transaction(engine) as uow:
            await uow.jobs.update(running)

        completion = JobCompletionService(engine)

        failed = await completion.finish(
            original.job.job_id,
            JobStatus.FAILED,
            error="Ошибка анализатора",
        )

        repeated = await submit(idempotency_key=key)

        assert repeated.created is False
        assert repeated.job == failed
        assert repeated.job.status == JobStatus.FAILED
        assert repeated.job.attempt_no == 1

    run_service(scenario)


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.FAILED,
        JobStatus.CANCELLED,
        JobStatus.TIMED_OUT,
    ],
)
def test_retry_with_new_key(run_service, status):
    async def scenario(engine, service, submit, first, second):
        key = str(uuid4())

        original = await submit(
            idempotency_key=key
        )

        running = original.job.transition(
            JobStatus.RUNNING
        )

        async with transaction(engine) as uow:
            await uow.jobs.update(running)

        completion = JobCompletionService(engine)

        finished = await completion.finish(
            original.job.job_id,
            status,
            error="Тестовое завершение",
        )

        same_key = await submit(
            idempotency_key=key
        )

        assert same_key.created is False
        assert same_key.job == finished

        retry = await submit(
            idempotency_key=str(uuid4())
        )

        assert retry.created is True

        assert retry.job.job_id != finished.job_id
        assert retry.job.attempt_no == 2
        assert retry.job.status == JobStatus.PENDING

        assert retry.job.started_at is None
        assert retry.job.finished_at is None

        assert retry.job.submission_id == (
            finished.submission_id
        )

        assert retry.job.submission_hash == (
            finished.submission_hash
        )

        assert retry.job.analyzer_id == (
            finished.analyzer_id
        )

        assert retry.job.config_hash == (
            finished.config_hash
        )

        async with transaction(engine) as uow:
            assert await uow.jobs.get(
                finished.job_id
            ) == finished

            assert await uow.jobs.get_error(
                finished.job_id
            ) == "Тестовое завершение"

            assert await uow.jobs.get_error(
                retry.job.job_id
            ) is None

            assert await uow.submissions.get(
                first.submission_id
            ) == first

    run_service(scenario)


def test_idempotency_after_service_recreation(
    run_service,
    analysis_content,
):
    async def scenario(engine, service, submit, first, second):
        key = str(uuid4())

        original = await submit(idempotency_key=key)

        new_service = JobSubmissionService(engine)

        repeated = await new_service.submit(
            submission_id=first.submission_id,
            analyzer_id="length",
            analyzer_version="1.0",
            context=analysis_content,
            idempotency_key=key,
        )

        assert repeated.created is False
        assert repeated.job == original.job

    run_service(scenario)


@pytest.mark.parametrize("amount", [2, 3, 20])
def test_concurrent_same_key(run_service, amount):
    async def scenario(engine, service, submit, first, second):
        key = str(uuid4())

        results = await asyncio.gather(
            *(
                submit(idempotency_key=key)
                for _ in range(amount)
            )
        )

        job_ids = {
            result.job.job_id
            for result in results
        }

        assert len(job_ids) == 1

        assert sum(
            result.created
            for result in results
        ) == 1

    run_service(scenario)


@pytest.mark.parametrize("amount", [3, 20])
def test_concurrent_different_keys(run_service, amount):
    async def scenario(engine, service, submit, first, second):
        results = await asyncio.gather(
            *(submit() for _ in range(amount))
        )

        assert all(
            result.created
            for result in results
        )

        job_ids = {
            result.job.job_id
            for result in results
        }

        attempt_numbers = {
            result.job.attempt_no
            for result in results
        }

        assert len(job_ids) == amount

        assert attempt_numbers == set(
            range(1, amount + 1)
        )

    run_service(scenario)


def test_original_submission_is_preserved(run_service):
    async def scenario(engine, service, submit, first, second):
        await submit()
        await submit()
        await submit()

        async with transaction(engine) as uow:
            saved = await uow.submissions.get(
                first.submission_id
            )

            assert saved == first

    run_service(scenario)


@pytest.mark.parametrize(
    "field,value",
    [
        ("analyzer_id", "template"),
        ("analyzer_version", "2.0"),
    ],
)
def test_attempt_number_is_independent(
    run_service,
    field,
    value,
):
    async def scenario(engine, service, submit, first, second):
        original = await submit()
        retry = await submit()

        another = await submit(
            **{field: value}
        )

        assert original.job.attempt_no == 1
        assert retry.job.attempt_no == 2
        assert another.job.attempt_no == 1

    run_service(scenario)


def test_attempt_number_for_another_submission(
    run_service,
):
    async def scenario(engine, service, submit, first, second):
        original = await submit()
        retry = await submit()

        another = await submit(
            submission_id=second.submission_id
        )

        assert original.job.attempt_no == 1
        assert retry.job.attempt_no == 2
        assert another.job.attempt_no == 1

    run_service(scenario)


@pytest.mark.parametrize("amount", [3, 5, 20])
def test_multiple_retries_preserve_history(
    run_service,
    amount,
):
    async def scenario(engine, service, submit, first, second):
        completion = JobCompletionService(engine)

        history = []

        for number in range(1, amount + 1):
            result = await submit()

            assert result.created is True
            assert result.job.attempt_no == number

            running = result.job.transition(
                JobStatus.RUNNING
            )

            async with transaction(engine) as uow:
                await uow.jobs.update(running)

            failed = await completion.finish(
                result.job.job_id,
                JobStatus.FAILED,
                error=f"Ошибка попытки {number}",
            )

            history.append(failed)

        async with transaction(engine) as uow:
            for job in history:
                saved = await uow.jobs.get(job.job_id)

                assert saved == job

                assert await uow.jobs.get_error(
                    job.job_id
                ) == f"Ошибка попытки {job.attempt_no}"

            assert await uow.submissions.get(
                first.submission_id
            ) == first

        assert len({
            job.job_id
            for job in history
        }) == amount

    run_service(scenario)