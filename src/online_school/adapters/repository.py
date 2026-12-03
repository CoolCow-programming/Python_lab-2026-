from __future__ import annotations

from typing import Protocol

from ..domain.errors import ErrorCode, SubmissionError
from .. domain.models import Submission


class SubmissionRepository(Protocol):
    def get(self, submission_id: str) -> Submission | None: ...
    def add(self, submission: Submission) -> None: ...
    def all(self) -> tuple[Submission, ...]: ...


class InMemorySubmissionRepository:
    def __init__(self) -> None:
        self._items: dict[str, Submission] = {}

    def get(self, submission_id: str) -> Submission | None:
        return self._items.get(submission_id)

    def add(self, submission: Submission) -> None:
        if submission.submission_id in self._items:
            raise SubmissionError(ErrorCode.CONFLICT,
                                  "submission_id", "Id уже добавлен")
        self._items[submission.submission_id] = submission

    def __len__(self) -> int:
        return len(self._items)

    def all(self) -> tuple[Submission, ...]:
        return tuple(self._items.values())
