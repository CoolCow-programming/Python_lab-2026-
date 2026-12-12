
from datetime import UTC
from itertools import product

import pytest

from online_school.domain.job import JobStatus


VALID_TRANSITIONS = (
    (JobStatus.PENDING, JobStatus.RUNNING),
    (JobStatus.PENDING, JobStatus.CANCELLED),
    (JobStatus.RUNNING, JobStatus.SUCCEEDED),
    (JobStatus.RUNNING, JobStatus.FAILED),
    (JobStatus.RUNNING, JobStatus.CANCELLED),
    (JobStatus.RUNNING, JobStatus.TIMED_OUT),
)

INVALID_TRANSITIONS = tuple(
    (source, target)
    for source, target in product(JobStatus, repeat=2)
    if (source, target) not in VALID_TRANSITIONS
)


def move_to_status(job, status):
    if status == JobStatus.PENDING:
        return job

    if status in (JobStatus.RUNNING, JobStatus.CANCELLED):
        return job.transition(status)

    return job.transition(JobStatus.RUNNING).transition(status)


def test_initial_state(job):
    assert job.status == JobStatus.PENDING
    assert job.attempt_no == 1
    assert job.created_at.tzinfo == UTC
    assert job.started_at is None
    assert job.finished_at is None
    assert not job.is_terminal


@pytest.mark.parametrize("source,target", INVALID_TRANSITIONS)
def test_invalid_transition(job, source, target):
    current = move_to_status(job, source)

    assert not current.can_transition(target)

    with pytest.raises(ValueError):
        current.transition(target)


@pytest.mark.parametrize("status", JobStatus)
def test_is_terminal(job, status):
    assert move_to_status(job, status).is_terminal == (
        status not in (JobStatus.PENDING, JobStatus.RUNNING)
    )


def test_running_timestamps(job):
    running = job.transition(JobStatus.RUNNING)

    assert running.created_at == job.created_at
    assert running.started_at is not None
    assert running.started_at >= running.created_at
    assert running.finished_at is None


@pytest.mark.parametrize("source,target", [
    (JobStatus.PENDING, JobStatus.CANCELLED),
    (JobStatus.RUNNING, JobStatus.SUCCEEDED),
    (JobStatus.RUNNING, JobStatus.FAILED),
    (JobStatus.RUNNING, JobStatus.CANCELLED),
    (JobStatus.RUNNING, JobStatus.TIMED_OUT),
])
def test_terminal_timestamps(job, source, target):
    current = move_to_status(job, source)
    finished = current.transition(target)

    assert finished.created_at == job.created_at
    assert finished.started_at == current.started_at
    assert finished.finished_at is not None
    assert finished.finished_at >= (
        current.started_at or current.created_at
    )


@pytest.mark.parametrize("source,target", VALID_TRANSITIONS)
def test_valid_transition(job, source, target):
    current = move_to_status(job, source)

    assert current.can_transition(target)

    updated = current.transition(target)

    assert updated.status == target
    assert current.status == source
    assert updated is not current

    for field in (
        "job_id",
        "submission_id",
        "submission_hash",
        "analyzer_id",
        "config_hash",
        "attempt_no",
        "created_at",
    ):
        assert getattr(updated, field) == getattr(current, field)
