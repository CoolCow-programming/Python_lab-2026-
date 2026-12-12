
from ..domain.job import AnalysisJob


class InMemoryJobRepository:
    def __init__(self) -> None:
        self._items: dict[str, AnalysisJob] = {}

    def add(self, job: AnalysisJob) -> None:
        if job.job_id in self._items:
            raise ValueError(
                f"Задание уже существует: {job.job_id}"
            )

        self._items[job.job_id] = job

    def get(self, job_id: str) -> AnalysisJob | None:
        return self._items.get(job_id)

    def update(self, job: AnalysisJob) -> None:
        if job.job_id not in self._items:
            raise KeyError(job.job_id)

        self._items[job.job_id] = job

    def all(self) -> tuple[AnalysisJob, ...]:
        return tuple(self._items.values())

    def __len__(self) -> int:
        return len(self._items)
