
from collections.abc import Iterable
from collections import Counter

from ..domain.models import Submission, Assignment
from .features import (
    tokenize_code,
    validate_code,
    exclude_template_tokens,
)
from .template import template_ranges


class TokenIndex:
    VERSION = 1

    def __init__(self) -> None:
        self._items: dict[
            tuple[str, str], set[str]
        ] = {}

    @staticmethod
    def extract_tokens(
        code: str,
        template: str = "",
    ) -> frozenset[str]:
        validate_code(code)

        tokens = tokenize_code(code)

        ranges = template_ranges(code, template)

        tokens = exclude_template_tokens(
            tokens, ranges
        )

        return frozenset(
            token.value for token in tokens
        )

    def build(
        self,
        submissions: Iterable[Submission],
        assignment: Assignment,
    ) -> None:
        self._items.clear()

        for submission in submissions:
            if submission.assignment_id != assignment.assignment_id:
                continue

            try:
                tokens = self.extract_tokens(
                    submission.code,
                    assignment.allowed_template,
                )
            except ValueError:
                continue

            for token in tokens:
                key = (
                    submission.assignment_id,
                    token,
                )

                self._items.setdefault(
                    key, set()
                ).add(submission.submission_id)

    def find_candidates(
        self,
        submission: Submission,
        assignment: Assignment,
        min_common_tokens: int = 1,
    ) -> frozenset[str]:
        if min_common_tokens <= 0:
            raise ValueError(
                "Количество общих токенов должно быть положительным"
            )

        if submission.assignment_id != assignment.assignment_id:
            raise ValueError("Передано неверное задание")

        try:
            tokens = self.extract_tokens(
                submission.code,
                assignment.allowed_template,
            )
        except ValueError:
            return frozenset()

        counts: Counter[str] = Counter()

        for token in tokens:
            key = (
                assignment.assignment_id,
                token,
            )

            counts.update(
                self._items.get(key, set())
            )

        return frozenset(
            submission_id
            for submission_id, count in counts.items()
            if count >= min_common_tokens
            and submission_id != submission.submission_id
        )
