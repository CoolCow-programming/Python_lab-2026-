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
    analysis_reports,
)
from online_school.adapters.db.unit_of_work import transaction
from online_school.adapters.db.job_repository import (
    PostgreSQLJobRepository,
)
from online_school.domain.analysis import make_report
from online_school.domain.job import JobStatus
from online_school.execution.completion import JobCompletionService
from online_school.execution.submission_service import (
    JobSubmissionService,
)
from online_school.execution.recovery import (
    JobRecoveryService,
    RESTART_ERROR,
)
from online_school.domain.attempt import AttemptStatus
from online_school.execution.attempt_service import (
    ExecutionAttemptService,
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
def run_recovery(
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

            try:
                async with engine.connect() as connection:
                    result = await connection.execute(
                        text("SELECT current_database()")
                    )

                    assert result.scalar_one() == (
                        "online_school_test"
                    )

                async with transaction(engine) as uow:
                    assert not await uow.jobs.get_unfinished(), (
                        "В тестовой базе есть посторонние "
                        "незавершённые задания"
                    )

                try:
                    async with transaction(engine) as uow:
                        await uow.submissions.add(submission)

                    service = JobSubmissionService(engine)

                    async def create_job(
                        status=JobStatus.PENDING,
                    ):
                        result = await service.submit(
                            submission_id=submission.submission_id,
                            analyzer_id="length",
                            analyzer_version="1.0",
                            context=analysis_content,
                            idempotency_key=str(uuid4()),
                        )

                        job = result.job

                        if status == JobStatus.PENDING:
                            return job

                        running = job.transition(
                            JobStatus.RUNNING
                        )

                        async with transaction(engine) as uow:
                            await uow.jobs.update(running)

                        if status == JobStatus.RUNNING:
                            return running

                        completion = JobCompletionService(
                            engine
                        )

                        if status == JobStatus.SUCCEEDED:
                            report = make_report(
                                submission=submission,
                                context=analysis_content,
                                analyzer_id="length",
                                version="1.0",
                                findings=(),
                                review_required=True,
                            )

                            return await completion.succeed(
                                job.job_id,
                                report,
                            )

                        return await completion.finish(
                            job.job_id,
                            status,
                            error="Тестовое завершение",
                        )

                    await scenario(
                        engine,
                        create_job,
                        submission,
                        analysis_content,
                    )

                finally:
                    async with engine.begin() as connection:
                        job_ids = analysis_jobs.select().with_only_columns(
                            analysis_jobs.c.job_id
                        ).where(
                            analysis_jobs.c.submission_id
                            == submission.submission_id
                        )

                        await connection.execute(
                            analysis_reports.delete().where(
                                analysis_reports.c.job_id.in_(
                                    job_ids
                                )
                            )
                        )

                        await connection.execute(
                            analysis_jobs.delete().where(
                                analysis_jobs.c.submission_id
                                == submission.submission_id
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


def test_recovery_without_unfinished_jobs(run_recovery):
    async def scenario(engine, create_job, submission, context):
        recovery = JobRecoveryService(engine)

        result = await recovery.recover()

        assert result.pending == ()
        assert result.interrupted == ()

    run_recovery(scenario)


@pytest.mark.parametrize("amount", [1, 3, 20])
def test_recover_pending_jobs(run_recovery, amount):
    async def scenario(engine, create_job, submission, context):
        original = []

        for _ in range(amount):
            original.append(
                await create_job(JobStatus.PENDING)
            )

        recovery = JobRecoveryService(engine)

        result = await recovery.recover()

        assert len(result.pending) == amount
        assert result.interrupted == ()

        assert {
            item.job.job_id
            for item in result.pending
        } == {
            job.job_id
            for job in original
        }

        for item in result.pending:
            assert item.job.status == JobStatus.PENDING
            assert item.submission == submission
            assert item.context == context
            assert item.analyzer_version == "1.0"

        async with transaction(engine) as uow:
            for job in original:
                assert await uow.jobs.get(
                    job.job_id
                ) == job

    run_recovery(scenario)


@pytest.mark.parametrize("amount", [1, 3, 20])
def test_recover_running_jobs(run_recovery, amount):
    async def scenario(engine, create_job, submission, context):
        original = []

        for _ in range(amount):
            original.append(
                await create_job(JobStatus.RUNNING)
            )

        recovery = JobRecoveryService(engine)

        result = await recovery.recover()

        assert result.pending == ()
        assert len(result.interrupted) == amount

        original_by_id = {
            job.job_id: job
            for job in original
        }

        async with transaction(engine) as uow:
            for job in result.interrupted:
                previous = original_by_id[job.job_id]

                assert job.status == JobStatus.FAILED
                assert job.finished_at is not None

                assert job.started_at == previous.started_at
                assert job.created_at == previous.created_at
                assert job.attempt_no == previous.attempt_no

                assert await uow.jobs.get(
                    job.job_id
                ) == job

                assert await uow.jobs.get_error(
                    job.job_id
                ) == RESTART_ERROR

                assert await uow.reports.get_by_job_id(
                    job.job_id
                ) is None

    run_recovery(scenario)


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.SUCCEEDED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
        JobStatus.TIMED_OUT,
    ],
)
def test_terminal_jobs_are_not_changed(
    run_recovery,
    status,
):
    async def scenario(engine, create_job, submission, context):
        original = await create_job(status)

        async with transaction(engine) as uow:
            original_error = await uow.jobs.get_error(
                original.job_id
            )

            original_report = await uow.reports.get_by_job_id(
                original.job_id
            )

        recovery = JobRecoveryService(engine)

        result = await recovery.recover()

        assert result.pending == ()
        assert result.interrupted == ()

        async with transaction(engine) as uow:
            assert await uow.jobs.get(
                original.job_id
            ) == original

            assert await uow.jobs.get_error(
                original.job_id
            ) == original_error

            assert await uow.reports.get_by_job_id(
                original.job_id
            ) == original_report

            if status == JobStatus.SUCCEEDED:
                assert original_report is not None

    run_recovery(scenario)


def test_mixed_recovery(run_recovery):
    async def scenario(engine, create_job, submission, context):
        pending = await create_job(JobStatus.PENDING)
        running = await create_job(JobStatus.RUNNING)
        succeeded = await create_job(JobStatus.SUCCEEDED)
        failed = await create_job(JobStatus.FAILED)
        cancelled = await create_job(JobStatus.CANCELLED)
        timed_out = await create_job(JobStatus.TIMED_OUT)

        recovery = JobRecoveryService(engine)

        result = await recovery.recover()

        assert len(result.pending) == 1
        assert len(result.interrupted) == 1

        assert result.pending[0].job == pending

        assert result.interrupted[0].job_id == (
            running.job_id
        )

        assert result.interrupted[0].status == (
            JobStatus.FAILED
        )

        async with transaction(engine) as uow:
            for job in (
                succeeded,
                failed,
                cancelled,
                timed_out,
            ):
                assert await uow.jobs.get(
                    job.job_id
                ) == job

            assert await uow.reports.get_by_job_id(
                succeeded.job_id
            ) is not None

    run_recovery(scenario)


def test_repeated_recovery(run_recovery):
    async def scenario(engine, create_job, submission, context):
        pending = await create_job(JobStatus.PENDING)
        running = await create_job(JobStatus.RUNNING)

        recovery = JobRecoveryService(engine)

        first = await recovery.recover()
        second = await recovery.recover()

        assert len(first.pending) == 1
        assert len(first.interrupted) == 1

        assert first.pending[0].job == pending

        assert second.pending == first.pending
        assert second.interrupted == ()

        async with transaction(engine) as uow:
            assert await uow.jobs.get(
                running.job_id
            ) == first.interrupted[0]

    run_recovery(scenario)


def test_recovery_preserves_attempt_history(run_recovery):
    async def scenario(engine, create_job, submission, context):
        first = await create_job(JobStatus.FAILED)
        second = await create_job(JobStatus.RUNNING)
        third = await create_job(JobStatus.PENDING)

        recovery = JobRecoveryService(engine)

        result = await recovery.recover()

        assert first.attempt_no == 1
        assert second.attempt_no == 2
        assert third.attempt_no == 3

        assert result.interrupted[0].attempt_no == 2
        assert result.pending[0].job.attempt_no == 3

        async with transaction(engine) as uow:
            assert await uow.jobs.get(
                first.job_id
            ) == first

            assert await uow.jobs.get(
                second.job_id
            ) == result.interrupted[0]

            assert await uow.jobs.get(
                third.job_id
            ) == third

            assert await uow.submissions.get(
                submission.submission_id
            ) == submission

    run_recovery(scenario)


def test_recovery_after_engine_restart(
    run_recovery,
    database_config,
):
    async def scenario(engine, create_job, submission, context):
        pending = await create_job(JobStatus.PENDING)
        running = await create_job(JobStatus.RUNNING)
        succeeded = await create_job(JobStatus.SUCCEEDED)

        async with transaction(engine) as uow:
            original_report = await uow.reports.get_by_job_id(
                succeeded.job_id
            )

        assert original_report is not None

        await engine.dispose()

        new_engine = build_engine(database_config)

        try:
            recovery = JobRecoveryService(new_engine)

            result = await recovery.recover()

            assert len(result.pending) == 1
            assert len(result.interrupted) == 1

            assert result.pending[0].job == pending

            assert result.interrupted[0].job_id == (
                running.job_id
            )

            assert result.interrupted[0].status == (
                JobStatus.FAILED
            )

            async with transaction(new_engine) as uow:
                assert await uow.jobs.get(
                    succeeded.job_id
                ) == succeeded

                assert await uow.reports.get_by_job_id(
                    succeeded.job_id
                ) == original_report

                assert await uow.submissions.get(
                    submission.submission_id
                ) == submission

        finally:
            await new_engine.dispose()

    run_recovery(scenario)


def test_recovery_rollback(run_recovery, monkeypatch):
    async def scenario(engine, create_job, submission, context):
        first = await create_job(JobStatus.RUNNING)
        second = await create_job(JobStatus.RUNNING)

        original_update = PostgreSQLJobRepository.update

        calls = 0

        async def broken_update(self, job, **kwargs):
            nonlocal calls

            await original_update(self, job, **kwargs)

            calls += 1

            if calls == 2:
                raise RuntimeError("Ошибка восстановления")

        monkeypatch.setattr(
            PostgreSQLJobRepository,
            "update",
            broken_update,
        )

        recovery = JobRecoveryService(engine)

        with pytest.raises(
            RuntimeError,
            match="Ошибка восстановления",
        ):
            await recovery.recover()

        assert calls == 2

        async with transaction(engine) as uow:
            assert await uow.jobs.get(
                first.job_id
            ) == first

            assert await uow.jobs.get(
                second.job_id
            ) == second

            assert await uow.jobs.get_error(
                first.job_id
            ) is None

            assert await uow.jobs.get_error(
                second.job_id
            ) is None

    run_recovery(scenario)


def test_recover_interrupted_attempt(run_recovery):
    async def scenario(engine, create_job, submission, context):
        job = await create_job(JobStatus.PENDING)

        attempts = ExecutionAttemptService(engine)
        attempt = await attempts.start(job.job_id)

        recovery = JobRecoveryService(engine)
        await recovery.recover()

        async with transaction(engine) as uow:
            recovered_job = await uow.jobs.get(job.job_id)
            recovered_attempt = await uow.attempts.get(
                attempt.attempt_id
            )

            assert recovered_job.status == JobStatus.FAILED

            assert recovered_attempt.status == (
                AttemptStatus.INTERRUPTED
            )

            assert recovered_attempt.error_code == (
                "PROCESS_RESTART"
            )

            assert recovered_attempt.finished_at is not None

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

        await recovery.recover()

        history = await attempts.get_history(job.job_id)

        assert history == [recovered_attempt]

    run_recovery(scenario)