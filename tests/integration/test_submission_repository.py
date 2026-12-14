import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select

from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import build_engine
from online_school.adapters.db.models import submissions
from online_school.adapters.db.submission_repository import (
    PostgreSQLSubmissionRepository,
)
from online_school.domain.errors import SubmissionError
from online_school.domain.hashing import submission_hash


@pytest.fixture
def database_config():
    config = DatabaseConfig.from_env()

    if config.database != "online_school_test":
        pytest.fail(
            "Интеграционные тесты разрешены только "
            "на базе online_school_test"
        )

    return config


@pytest.fixture
def run_repository(database_config):
    def run(scenario):
        async def main():
            engine = build_engine(database_config)

            try:
                async with engine.connect() as connection:
                    transaction = await connection.begin()

                    try:
                        repository = PostgreSQLSubmissionRepository(
                            connection
                        )

                        await scenario(repository, connection)
                    finally:
                        if transaction.is_active:
                            await transaction.rollback()
            finally:
                await engine.dispose()

        asyncio.run(main())

    return run


@pytest.fixture
def make_submission(valid_submission):
    def factory(**kwargs):
        values = {
            "submission_id": str(uuid4()),
        }

        values.update(kwargs)

        return replace(valid_submission, **values)

    return factory


def test_add_and_get(run_repository, make_submission):
    submission = make_submission()

    async def scenario(repository, connection):
        await repository.add(submission)

        saved = await repository.get(
            submission.submission_id
        )

        assert saved == submission

    run_repository(scenario)


def test_get_unknown_submission(run_repository):
    async def scenario(repository, connection):
        saved = await repository.get(str(uuid4()))

        assert saved is None

    run_repository(scenario)


def test_duplicate_submission(run_repository, make_submission):
    submission = make_submission()

    async def scenario(repository, connection):
        await repository.add(submission)

        with pytest.raises(SubmissionError):
            await repository.add(submission)

        saved = await repository.get(
            submission.submission_id
        )

        assert saved == submission

    run_repository(scenario)


@pytest.mark.parametrize(
    "field",
    ["text", "code", "student_id", "assignment_id"],
)
def test_original_submission_is_immutable(
    run_repository,
    make_submission,
    field,
):
    submission = make_submission()

    modified = replace(
        submission,
        **{field: "modified-value"},
    )

    async def scenario(repository, connection):
        await repository.add(submission)

        with pytest.raises(SubmissionError):
            await repository.add(modified)

        saved = await repository.get(
            submission.submission_id
        )

        assert saved == submission
        assert saved != modified

    run_repository(scenario)


@pytest.mark.parametrize("amount", [1, 3, 20])
def test_count_submissions(
    run_repository,
    make_submission,
    amount,
):
    async def scenario(repository, connection):
        initial_count = await repository.count()

        for _ in range(amount):
            await repository.add(make_submission())

        assert await repository.count() == (
            initial_count + amount
        )

    run_repository(scenario)


def test_get_all_submissions(
    run_repository,
    make_submission,
):
    items = [
        make_submission()
        for _ in range(3)
    ]

    async def scenario(repository, connection):
        for submission in items:
            await repository.add(submission)

        saved = await repository.all()

        saved_by_id = {
            item.submission_id: item
            for item in saved
        }

        assert isinstance(saved, tuple)

        for submission in items:
            assert (
                saved_by_id[submission.submission_id]
                == submission
            )

        ids = [
            item.submission_id
            for item in saved
        ]

        assert ids == sorted(ids)

    run_repository(scenario)


def test_submission_hash_is_saved(
    run_repository,
    make_submission,
):
    submission = make_submission()

    async def scenario(repository, connection):
        await repository.add(submission)

        statement = select(
            submissions.c.submission_hash
        ).where(
            submissions.c.submission_id
            == submission.submission_id
        )

        result = await connection.execute(statement)

        assert result.scalar_one() == submission_hash(
            submission
        )

    run_repository(scenario)


def test_transaction_rollback(
    database_config,
    make_submission,
):
    submission = make_submission()

    async def scenario():
        engine = build_engine(database_config)

        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()

                repository = PostgreSQLSubmissionRepository(
                    connection
                )

                await repository.add(submission)

                assert await repository.get(
                    submission.submission_id
                ) == submission

                await transaction.rollback()

            async with engine.connect() as connection:
                repository = PostgreSQLSubmissionRepository(
                    connection
                )

                assert await repository.get(
                    submission.submission_id
                ) is None
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_submission_persists_after_reconnect(
    database_config,
    make_submission,
):
    submission = make_submission()

    async def scenario():
        engine = build_engine(database_config)

        try:
            async with engine.begin() as connection:
                repository = PostgreSQLSubmissionRepository(
                    connection
                )

                await repository.add(submission)
        finally:
            await engine.dispose()

        new_engine = build_engine(database_config)

        try:
            async with new_engine.connect() as connection:
                repository = PostgreSQLSubmissionRepository(
                    connection
                )

                saved = await repository.get(
                    submission.submission_id
                )

                assert saved == submission
        finally:
            try:
                async with new_engine.begin() as connection:
                    await connection.execute(
                        submissions.delete().where(
                            submissions.c.submission_id
                            == submission.submission_id
                        )
                    )
            finally:
                await new_engine.dispose()

    asyncio.run(scenario())