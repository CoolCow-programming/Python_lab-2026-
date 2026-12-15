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
from online_school.domain.decision import DecisionOutcome, TeacherDecision
from online_school.domain.analysis import make_report
from online_school.domain.job import AnalysisJob, JobStatus
from online_school.domain.attempt import AttemptStatus
from online_school.execution.recovery import JobRecoveryService
from online_school.execution.completion import JobCompletionService
from online_school.execution.metrics import ExecutionMetricsService
from online_school.execution.attempt_service import (
    ExecutionAttemptService,
)
from online_school.adapters.db.report_repository import (
    PostgreSQLReportRepository,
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

        repeated = await service.succeed(
            job.job_id,
            report,
        )

        assert repeated == finished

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


def test_start_execution_attempt(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        attempt = await attempts.start(job.job_id)

        assert attempt.job_id == job.job_id
        assert attempt.attempt_no == 1
        assert attempt.status == AttemptStatus.RUNNING
        assert attempt.finished_at is None

        async with transaction(engine) as uow:
            saved_job = await uow.jobs.get(job.job_id)

            assert saved_job.status == JobStatus.RUNNING

            assert await uow.attempts.get(
                attempt.attempt_id
            ) == attempt

    run_transaction(scenario)


def test_cannot_start_two_active_attempts(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        await attempts.start(job.job_id)

        with pytest.raises(RuntimeError):
            await attempts.start(job.job_id)

        history = await attempts.get_history(job.job_id)

        assert len(history) == 1

    run_transaction(scenario)


@pytest.mark.parametrize("status", [
    AttemptStatus.FAILED,
    AttemptStatus.TIMED_OUT,
])
def test_start_next_attempt(run_transaction, status):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        first = await attempts.start(job.job_id)

        finished = await attempts.finish(
            job.job_id,
            first.attempt_id,
            status,
            error_code="TRANSIENT_ERROR",
        )

        second = await attempts.start(job.job_id)

        assert finished.status == status
        assert finished.finished_at is not None
        assert finished.duration_ms >= 0
        assert finished.error_code == "TRANSIENT_ERROR"

        assert second.attempt_no == 2
        assert second.attempt_id != first.attempt_id

        history = await attempts.get_history(job.job_id)

        assert history == [finished, second]

        async with transaction(engine) as uow:
            saved_job = await uow.jobs.get(job.job_id)

            assert saved_job.status == JobStatus.RUNNING

    run_transaction(scenario)


def test_successful_attempt_completion(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        attempt = await attempts.start(job.job_id)

        finished = await service.succeed(
            job.job_id,
            report,
            attempt_id=attempt.attempt_id,
        )

        assert finished.status == JobStatus.SUCCEEDED

        history = await attempts.get_history(job.job_id)

        assert len(history) == 1
        assert history[0].status == AttemptStatus.SUCCEEDED
        assert history[0].finished_at is not None

        async with transaction(engine) as uow:
            assert await uow.reports.get_by_job_id(
                job.job_id
            ) == report

    run_transaction(scenario)


@pytest.mark.parametrize(
    ("job_status", "attempt_status"),
    [
        (JobStatus.FAILED, AttemptStatus.FAILED),
        (JobStatus.CANCELLED, AttemptStatus.CANCELLED),
        (JobStatus.TIMED_OUT, AttemptStatus.TIMED_OUT),
    ],
)
def test_terminal_attempt_completion(
    run_transaction,
    job_status,
    attempt_status,
):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        attempt = await attempts.start(job.job_id)

        finished = await service.finish(
            job.job_id,
            job_status,
            attempt_id=attempt.attempt_id,
            error_code="TEST_ERROR",
        )

        assert finished.status == job_status

        history = await attempts.get_history(job.job_id)

        assert len(history) == 1
        assert history[0].status == attempt_status
        assert history[0].finished_at is not None
        assert history[0].error_code == "TEST_ERROR"

        async with transaction(engine) as uow:
            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_cannot_start_attempt_after_completion(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        attempt = await attempts.start(job.job_id)

        await service.succeed(
            job.job_id,
            report,
            attempt_id=attempt.attempt_id,
        )

        with pytest.raises(ValueError):
            await attempts.start(job.job_id)

    run_transaction(scenario)


def test_attempt_completion_rollback(
    run_transaction,
    monkeypatch,
):
    original_add = PostgreSQLReportRepository.add

    async def broken_add(self, job_id, report):
        await original_add(self, job_id, report)
        raise RuntimeError("Simulated storage failure")

    monkeypatch.setattr(
        PostgreSQLReportRepository,
        "add",
        broken_add,
    )

    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        attempt = await attempts.start(job.job_id)

        with pytest.raises(
            RuntimeError,
            match="Simulated storage failure",
        ):
            await service.succeed(
                job.job_id,
                report,
                attempt_id=attempt.attempt_id,
            )

        async with transaction(engine) as uow:
            saved_job = await uow.jobs.get(job.job_id)

            saved_attempt = await uow.attempts.get(
                attempt.attempt_id
            )

            assert saved_job.status == JobStatus.RUNNING
            assert saved_attempt.status == AttemptStatus.RUNNING
            assert saved_attempt.finished_at is None

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_idempotent_attempt_completion(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        attempt = await attempts.start(job.job_id)

        first = await service.succeed(
            job.job_id,
            report,
            attempt_id=attempt.attempt_id,
        )

        original_history = await attempts.get_history(
            job.job_id
        )

        repeated_report = replace(
            report,
            report_id=str(uuid4()),
        )

        second = await service.succeed(
            job.job_id,
            repeated_report,
            attempt_id=attempt.attempt_id,
        )

        assert first == second

        assert await attempts.get_history(
            job.job_id
        ) == original_history

        async with transaction(engine) as uow:
            assert await uow.reports.get_by_job_id(
                job.job_id
            ) == report

            assert await uow.reports.get(
                repeated_report.report_id
            ) is None

    run_transaction(scenario)


def test_completion_rejects_wrong_attempt(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        attempt = await attempts.start(job.job_id)

        with pytest.raises(ValueError):
            await service.succeed(
                job.job_id,
                report,
                attempt_id=str(uuid4()),
            )

        async with transaction(engine) as uow:
            saved_attempt = await uow.attempts.get(
                attempt.attempt_id
            )

            assert saved_attempt.status == AttemptStatus.RUNNING

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_concurrent_attempt_start(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)

        results = await asyncio.gather(
            attempts.start(job.job_id),
            attempts.start(job.job_id),
            return_exceptions=True,
        )

        errors = [
            result
            for result in results
            if isinstance(result, RuntimeError)
        ]

        assert len(errors) == 1

        history = await attempts.get_history(job.job_id)

        assert len(history) == 1
        assert history[0].attempt_no == 1

    run_transaction(scenario)


def test_crash_before_result_save(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)
        attempt = await attempts.start(job.job_id)

        # Отчёт вычислен, но ещё не сохранён.
        # Имитируем перезапуск сервиса.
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

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

    run_transaction(scenario)


def test_crash_after_result_save(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)
        attempt = await attempts.start(job.job_id)

        # Результат сохранён, подтверждение потеряно.
        await service.succeed(
            job.job_id,
            report,
            attempt_id=attempt.attempt_id,
        )

        recovery = JobRecoveryService(engine)
        await recovery.recover()

        restarted_service = JobCompletionService(engine)

        repeated_report = replace(
            report,
            report_id=str(uuid4()),
        )

        result = await restarted_service.succeed(
            job.job_id,
            repeated_report,
            attempt_id=attempt.attempt_id,
        )

        assert result.status == JobStatus.SUCCEEDED

        async with transaction(engine) as uow:
            assert await uow.reports.get_by_job_id(
                job.job_id
            ) == report

            assert await uow.reports.get(
                repeated_report.report_id
            ) is None

            history = await uow.attempts.get_by_job_id(
                job.job_id
            )

            assert len(history) == 1
            assert history[0].status == AttemptStatus.SUCCEEDED

    run_transaction(scenario)


def test_completion_commit_failure(run_transaction):
    async def scenario(engine, service, submission, job, report):
        from sqlalchemy import event

        attempts = ExecutionAttemptService(engine)
        attempt = await attempts.start(job.job_id)

        def fail_commit(connection):
            raise RuntimeError("COMMIT_ERROR")

        event.listen(
            engine.sync_engine,
            "commit",
            fail_commit,
        )

        try:
            with pytest.raises(
                RuntimeError,
                match="COMMIT_ERROR",
            ):
                await service.succeed(
                    job.job_id,
                    report,
                    attempt_id=attempt.attempt_id,
                )
        finally:
            event.remove(
                engine.sync_engine,
                "commit",
                fail_commit,
            )

        async with transaction(engine) as uow:
            saved_job = await uow.jobs.get(job.job_id)

            saved_attempt = await uow.attempts.get(
                attempt.attempt_id
            )

            assert saved_job.status == JobStatus.RUNNING
            assert saved_attempt.status == AttemptStatus.RUNNING

            assert await uow.reports.get_by_job_id(
                job.job_id
            ) is None

        result = await service.succeed(
            job.job_id,
            report,
            attempt_id=attempt.attempt_id,
        )

        assert result.status == JobStatus.SUCCEEDED

    run_transaction(scenario)


def test_execution_metrics(run_transaction):
    async def scenario(engine, service, submission, job, report):
        metrics = ExecutionMetricsService(engine)
        attempts = ExecutionAttemptService(engine)

        before = await metrics.collect()

        first = await attempts.start(job.job_id)

        await attempts.finish(
            job.job_id,
            first.attempt_id,
            AttemptStatus.FAILED,
            error_code="TRANSIENT_ERROR",
        )

        second = await attempts.start(job.job_id)

        await service.succeed(
            job.job_id,
            report,
            attempt_id=second.attempt_id,
        )

        after = await metrics.collect()

        assert after["total_jobs"] == before["total_jobs"]

        assert after["jobs_by_status"]["succeeded"] == (
            before["jobs_by_status"]["succeeded"] + 1
        )

        assert after["total_retries"] == (
            before["total_retries"] + 1
        )

        assert after["average_duration_ms"] is not None
        assert after["average_duration_ms"] >= 0

        assert sum(
            after["jobs_by_status"].values()
        ) == after["total_jobs"]

    run_transaction(scenario)


def test_teacher_decision_history(run_transaction):
    async def scenario(engine, service, submission, job, report):
        attempts = ExecutionAttemptService(engine)
        attempt = await attempts.start(job.job_id)

        await service.succeed(
            job.job_id,
            report,
            attempt_id=attempt.attempt_id,
        )

        first = TeacherDecision(
            report_id=report.report_id,
            teacher_id="teacher-1",
            outcome=DecisionOutcome.NEEDS_CLARIFICATION,
            rationale="Требуется пояснение",
        )

        second = TeacherDecision(
            report_id=report.report_id,
            teacher_id="teacher-2",
            outcome=DecisionOutcome.NO_ISSUE,
            rationale="Нарушений не обнаружено",
        )

        try:
            async with transaction(engine) as uow:
                await uow.decisions.add(first)

            async with transaction(engine) as uow:
                await uow.decisions.add(second)

            async with transaction(engine) as uow:
                history = await uow.decisions.get_by_report_id(
                    report.report_id
                )

                assert history == [first, second]
                assert await uow.decisions.get(first.decision_id) == first
                assert await uow.decisions.get(second.decision_id) == second

        finally:
            from sqlalchemy import delete
            from online_school.adapters.db.models import teacher_decisions

            async with engine.begin() as connection:
                await connection.execute(
                    delete(teacher_decisions).where(
                        teacher_decisions.c.report_id == report.report_id
                    )
                )

    run_transaction(scenario)
