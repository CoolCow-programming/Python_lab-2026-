
import pytest

from online_school.adapters.job_repository import InMemoryJobRepository
from online_school.domain.job import JobStatus


@pytest.fixture
def repository():
    return InMemoryJobRepository()


def test_empty_repository(repository):
    assert len(repository) == 0
    assert repository.all() == ()
    assert repository.get("unknown") is None


def test_add_and_get(repository, job):
    repository.add(job)

    assert repository.get(job.job_id) == job
    assert len(repository) == 1
    assert repository.all() == (job,)


def test_duplicate_job(repository, job):
    repository.add(job)

    with pytest.raises(ValueError):
        repository.add(job)

    assert len(repository) == 1
    assert repository.get(job.job_id) == job


@pytest.mark.parametrize("status", [
    JobStatus.RUNNING,
    JobStatus.CANCELLED,
])
def test_update(repository, job, status):
    repository.add(job)

    updated = job.transition(status)
    repository.update(updated)

    assert repository.get(job.job_id) == updated
    assert repository.all() == (updated,)
    assert len(repository) == 1
    assert job.status == JobStatus.PENDING


def test_update_unknown_job(repository, job):
    with pytest.raises(KeyError):
        repository.update(job)

    assert len(repository) == 0


@pytest.mark.parametrize("count", [1, 3, 20])
def test_multiple_jobs(repository, make_job, count):
    jobs = tuple(make_job(job_id=f"job-{i}") for i in range(count))

    for job in jobs:
        repository.add(job)

    assert len(repository) == count
    assert repository.all() == jobs

    for job in jobs:
        assert repository.get(job.job_id) == job


def test_independent_job_states(repository, job, make_job):
    second = make_job(job_id="job-2")

    repository.add(job)
    repository.add(second)
    repository.update(job.transition(JobStatus.RUNNING))

    assert repository.get(job.job_id).status == JobStatus.RUNNING
    assert repository.get(second.job_id).status == JobStatus.PENDING
    assert len(repository) == 2
