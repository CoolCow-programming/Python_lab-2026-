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
from online_school.adapters.db.report_repository import (
    PostgreSQLReportRepository,
)
from online_school.adapters.db.submission_repository import (
    PostgreSQLSubmissionRepository,
)
from online_school.domain.analysis import (
    Finding,
    Evidence,
    make_report,
)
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
                        submission_repo = (
                            PostgreSQLSubmissionRepository(
                                connection
                            )
                        )

                        job_repo = PostgreSQLJobRepository(
                            connection
                        )

                        report_repo = PostgreSQLReportRepository(
                            connection
                        )

                        async def make_submission():
                            submission = replace(
                                valid_submission,
                                submission_id=str(uuid4()),
                            )

                            await submission_repo.add(submission)

                            return submission

                        async def make_job_and_report(
                            submission,
                            attempt_no=1,
                        ):
                            evidence = Evidence(
                                submission_id=(
                                    submission.submission_id
                                ),
                                field="code",
                                start_line=1,
                                end_line=1,
                            )

                            finding = Finding(
                                kind="rubric_feedback",
                                score=0.8,
                                evidence=(evidence,),
                                explanation="Анализ завершён",
                            )

                            report = make_report(
                                submission=submission,
                                context=analysis_content,
                                analyzer_id="length",
                                version="1.0",
                                findings=(finding,),
                                review_required=True,
                            )

                            job = AnalysisJob(
                                job_id=str(uuid4()),
                                submission_id=(
                                    submission.submission_id
                                ),
                                submission_hash=(
                                    report.submission_hash
                                ),
                                analyzer_id=report.analyzer_id,
                                config_hash=report.config_hash,
                                attempt_no=attempt_no,
                            )

                            await job_repo.add(
                                job,
                                idempotency_key=str(uuid4()),
                                analyzer_version="1.0",
                                context=analysis_content,
                            )

                            running = job.transition(
                                JobStatus.RUNNING
                            )

                            await job_repo.update(running)

                            return running, report

                        await scenario(
                            report_repo,
                            make_submission,
                            make_job_and_report,
                            connection,
                        )
                    finally:
                        if transaction.is_active:
                            await transaction.rollback()
            finally:
                await engine.dispose()

        asyncio.run(main())

    return run


def test_add_and_get_report(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        job, report = await make_pair(submission)

        await repo.add(job.job_id, report)

        saved = await repo.get(report.report_id)

        assert saved == report

    run_repository(scenario)


def test_get_unknown_report(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        assert await repo.get(str(uuid4())) is None

    run_repository(scenario)


def test_get_by_job_id(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        job, report = await make_pair(submission)

        await repo.add(job.job_id, report)

        saved = await repo.get_by_job_id(job.job_id)

        assert saved == report

    run_repository(scenario)


def test_get_report_for_unknown_job(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        assert await repo.get_by_job_id(str(uuid4())) is None

    run_repository(scenario)


def test_job_without_report(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        job, _ = await make_pair(submission)

        assert await repo.get_by_job_id(job.job_id) is None

    run_repository(scenario)


def test_duplicate_report_id(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()

        first_job, first_report = await make_pair(
            submission,
            attempt_no=1,
        )

        second_job, second_report = await make_pair(
            submission,
            attempt_no=2,
        )

        await repo.add(first_job.job_id, first_report)

        duplicate = replace(
            second_report,
            report_id=first_report.report_id,
        )

        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await repo.add(second_job.job_id, duplicate)

        assert await repo.get(
            first_report.report_id
        ) == first_report

        assert await repo.get_by_job_id(
            second_job.job_id
        ) is None

    run_repository(scenario)


def test_one_report_per_job(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        job, report = await make_pair(submission)

        await repo.add(job.job_id, report)

        second_report = replace(
            report,
            report_id=str(uuid4()),
        )

        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await repo.add(job.job_id, second_report)

        assert await repo.get_by_job_id(job.job_id) == report

        assert await repo.get(
            second_report.report_id
        ) is None

    run_repository(scenario)


def test_report_requires_existing_job(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        _, report = await make_pair(submission)

        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await repo.add(str(uuid4()), report)

        assert await repo.get(report.report_id) is None

    run_repository(scenario)


@pytest.mark.parametrize("amount", [1, 3, 20])
def test_get_reports_by_submission(run_repository, amount):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        reports = []

        for number in range(1, amount + 1):
            job, report = await make_pair(
                submission,
                attempt_no=number,
            )

            await repo.add(job.job_id, report)

            reports.append(report)

        saved = await repo.get_by_submission_id(
            submission.submission_id
        )

        assert isinstance(saved, tuple)
        assert len(saved) == amount

        expected = tuple(
            sorted(
                reports,
                key=lambda report: (
                    report.created_at,
                    report.report_id,
                ),
            )
        )

        assert saved == expected

    run_repository(scenario)


def test_reports_from_different_submissions(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        first_submission = await make_submission()
        second_submission = await make_submission()

        first_job, first_report = await make_pair(
            first_submission
        )

        second_job, second_report = await make_pair(
            second_submission
        )

        await repo.add(first_job.job_id, first_report)
        await repo.add(second_job.job_id, second_report)

        assert await repo.get_by_submission_id(
            first_submission.submission_id
        ) == (first_report,)

        assert await repo.get_by_submission_id(
            second_submission.submission_id
        ) == (second_report,)

    run_repository(scenario)


def test_submission_without_reports(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()

        assert await repo.get_by_submission_id(
            submission.submission_id
        ) == ()

    run_repository(scenario)


def test_unknown_submission_reports(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        assert await repo.get_by_submission_id(
            str(uuid4())
        ) == ()

    run_repository(scenario)


@pytest.mark.parametrize("amount", [1, 3, 20])
def test_count_reports(run_repository, amount):
    async def scenario(repo, make_submission, make_pair, conn):
        initial_count = await repo.count()
        submission = await make_submission()

        for number in range(1, amount + 1):
            job, report = await make_pair(
                submission,
                attempt_no=number,
            )

            await repo.add(job.job_id, report)

        assert await repo.count() == initial_count + amount

    run_repository(scenario)


def test_get_all_reports(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        reports = []

        for number in range(1, 4):
            job, report = await make_pair(
                submission,
                attempt_no=number,
            )

            await repo.add(job.job_id, report)
            reports.append(report)

        saved = await repo.all()

        assert isinstance(saved, tuple)

        for report in reports:
            assert report in saved

    run_repository(scenario)


def test_nested_report_data_is_preserved(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        job, report = await make_pair(submission)

        await repo.add(job.job_id, report)

        saved = await repo.get(report.report_id)

        assert saved == report
        assert isinstance(saved.findings, tuple)
        assert isinstance(saved.findings[0], Finding)
        assert isinstance(saved.findings[0].evidence, tuple)
        assert isinstance(saved.findings[0].evidence[0], Evidence)

    run_repository(scenario)


def test_report_without_findings(run_repository):
    async def scenario(repo, make_submission, make_pair, conn):
        submission = await make_submission()
        job, report = await make_pair(submission)

        report = replace(report, findings=())

        await repo.add(job.job_id, report)

        saved = await repo.get(report.report_id)

        assert saved == report
        assert saved.findings == ()

    run_repository(scenario)