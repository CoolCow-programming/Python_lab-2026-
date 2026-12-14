from dataclasses import dataclass
from enum import StrEnum

from .models import Submission


class Role(StrEnum):
    STUDENT = "student"
    TEACHER = "teacher"


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: str
    role: Role
    assignment_ids: frozenset[str] = frozenset()

    def can_access(
        self,
        submission: Submission,
    ) -> bool:
        if self.role == Role.STUDENT:
            return (
                submission.student_id == self.user_id
            )

        if self.role == Role.TEACHER:
            return (
                submission.assignment_id
                in self.assignment_ids
            )

        return False

    def can_submit(
        self,
        submission: Submission,
    ) -> bool:
        return (
            self.role == Role.STUDENT
            and submission.student_id == self.user_id
        )