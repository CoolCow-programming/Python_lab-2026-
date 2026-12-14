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
from online_school.adapters.db.job_repository import (
    PostgreSQLJobRepository,
)
from online_school.adapters.db.unit_of_work import transaction
from online_school.domain.analysis import make_report
from online_school.domain.job import AnalysisJob, JobStatus
from online_school.execution.completion import JobCompletionService


@pytest.fixture
def database_config():
    config = DatabaseConfig.from_env()

    if config.database != "online_school_test":
        pytest.fail(
            "Тесты разрешены только на базе online_school_test"
        )

    return config


@pytest.fixture
def run_transaction(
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

                    service = JobCompletionService(engine)

                    await scenario(
                        engine,
                        service,
                        submission,
                        job,
                        report,
                    )

                finally:
                    async with engine.begin() as connection:
                        await connection.execute(
                            analysis_reports.delete().where(
                                analysis_reports.c.job_id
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


async def start_job(engine, job):
    running = job.transition(JobStatus.RUNNING)

    async with transaction(engine) as uow:
        await uow.jobs.update(running)

    return running


def test_transaction_commit(run_transaction):
    async def scenario(engine, service, submission, job, report):
        async with transaction(engine) as uow:
            assert await uow.submissions.get(
                submission.submission_id
            ) == submission

            assert await uow.jobs.get(job.job_id) == job

    run_transaction(scenario)


def test_transaction_rollback(run_transaction):
    async def scenario(engine, service, submission, job, report):
        another = replace(
            submission,
            submission_id=str(uuid4()),
        )

        with pytest.raises(RuntimeError, match="Rollback"):
            async with transaction(engine) as uow:
                await uow.submissions.add(another)

                raise RuntimeError("Rollback")

        async with transaction(engine) as uow:
            assert await uow.submissions.get(
                another.submission_id
            ) is None

    run_transaction(scenario)


def test_successful_completion(run_transaction):
    async def scenario(engine, service, submission, job, report):
        await start_job(engine, job)

        finished = await service.succeed(
            job.job_id,
            report,
        )

        assert finished.status == JobStatus.SUCCEEDED
        assert finished.finished_at is not None

        async with transaction(engine) as uow:
            saved_job = await uow.jobs.get(job.job_id)

            saved_report = await uow.reports.get_by_job_id(
                job.job_id
            )

            assert saved_job == finished
            assert saved_report == report

    run_transaction(scenario)


def test_atomic_completion_rollback(
    run_transaction,
    monkeypatch,
):
    async def scenario(engine, service, submission, job, report):
        running = await start_job(engine, job)

        original_update = PostgreSQLJobRepository.update

        async def broken_update(self, job, **kwargs):
            await original_update(self, job, **kwargs)

            raise RuntimeError("Ошибка завершения транзакции")

        monkeypatch.setattr(
            PostgreSQLJobRepository,
            "update",
            broken_update,
        )

        with pytest.raises(
            RuntimeError,
            match="Ошибка завершения транзакции",
        ):
            await service.succeed(job.job_id, report)

        async with transaction(engine) as uow:
            saved_job = await uow.jobs.get(job.job_id)

            saved_report = await uow.reports.get_by_job_id(
                job.job_id
            )

            assert saved_job == running
            assert saved_job.status == JobStatus.RUNNING
            assert saved_job.finished_at is None
            assert saved_report is None

    run_transaction(scenario)


@pytest.mark.parametrize(
    "field",
    [
        "submission_id",
        "submission_hash",
        "analyzer_id",
        "analyzer_version",
        "config_hash",
        "assignment_id",
    ],
)
def test_invalid_report(run_transaction, field):
    async def scenario(engine, service, submission, job, report):
        running = await start_job(engine, job)

        invalid = replace(
            report,
            **{field: "invalid-value"},
        )

        with pytest.raises(
            ValueError,
            match="Отчёт не соответствует заданию",
        ):
            await service.succeed(job.job_id, invalid)

        async with transaction(engine) as uow:
            assert await uow.jobs.get(job.job_id) == running

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_pending_job_cannot_succeed(run_transaction):
    async def scenario(engine, service, submission, job, report):
        with pytest.raises(ValueError):
            await service.succeed(job.job_id, report)

        async with transaction(engine) as uow:
            assert await uow.jobs.get(job.job_id) == job

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_unknown_job_cannot_succeed(run_transaction):
    async def scenario(engine, service, submission, job, report):
        with pytest.raises(KeyError):
            await service.succeed(str(uuid4()), report)

    run_transaction(scenario)


def test_repeated_completion(run_transaction):
    async def scenario(engine, service, submission, job, report):
        await start_job(engine, job)

        finished = await service.succeed(
            job.job_id,
            report,
        )

        with pytest.raises(ValueError):
            await service.succeed(job.job_id, report)

        async with transaction(engine) as uow:
            assert await uow.jobs.get(job.job_id) == finished

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) == report

    run_transaction(scenario)


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.FAILED,
        JobStatus.CANCELLED,
        JobStatus.TIMED_OUT,
    ],
)
def test_finish_without_report(run_transaction, status):
    async def scenario(engine, service, submission, job, report):
        await start_job(engine, job)

        finished = await service.finish(
            job.job_id,
            status,
            error="Тестовое завершение",
        )

        assert finished.status == status
        assert finished.finished_at is not None

        async with transaction(engine) as uow:
            assert await uow.jobs.get(job.job_id) == finished

            assert await uow.jobs.get_error(job.job_id) == (
                "Тестовое завершение"
            )

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_cancel_pending_job(run_transaction):
    async def scenario(engine, service, submission, job, report):
        cancelled = await service.finish(
            job.job_id,
            JobStatus.CANCELLED,
        )

        assert cancelled.status == JobStatus.CANCELLED
        assert cancelled.started_at is None
        assert cancelled.finished_at is not None

        async with transaction(engine) as uow:
            assert await uow.jobs.get(job.job_id) == cancelled

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


@pytest.mark.parametrize(
    "status",
    [
        JobStatus.PENDING,
        JobStatus.RUNNING,
        JobStatus.SUCCEEDED,
    ],
)
def test_finish_rejects_invalid_status(run_transaction, status):
    async def scenario(engine, service, submission, job, report):
        running = await start_job(engine, job)

        with pytest.raises(ValueError):
            await service.finish(job.job_id, status)

        async with transaction(engine) as uow:
            assert await uow.jobs.get(job.job_id) == running

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_unknown_job_cannot_finish(run_transaction):
    async def scenario(engine, service, submission, job, report):
        with pytest.raises(KeyError):
            await service.finish(
                str(uuid4()),
                JobStatus.FAILED,
            )

    run_transaction(scenario)