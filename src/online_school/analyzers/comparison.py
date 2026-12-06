from collections.abc import Iterable
from ..domain.models import Submission, Assignment
from ..domain.comparison import ComparisonResult
from ..domain.analysis import Evidence
from .features import InvalidCodeError
from .cache import FeatureCache
from .index import TokenIndex
from .similarity import jaccard_similarity
from .template import template_ranges


class ComprasionService:
    def __init__(self):
        self._cache = FeatureCache()

    @staticmethod
    def build_evidence(
        submission_id: str,
        feature_ranges: dict[
            tuple[str, ...],
            tuple[tuple[int, int], ...]
        ],
        common_features: frozenset[tuple[str, ...]],
    ) -> tuple[Evidence, ...]:
        ranges: set[tuple[int, int]] = set()
        for gram in common_features:
            ranges.update(feature_ranges[gram])
        return tuple(
            Evidence(
                submission_id=submission_id,
                field="code",
                start_line=start,
                end_line=end,
            )
            for start, end in sorted(ranges)
        )

    @staticmethod
    def build_template_evidence(
        submission: Submission,
        template: str,
    ) -> tuple[Evidence, ...]:
        ranges = template_ranges(
            submission.code,
            template,
        )

        return tuple(
            Evidence(
                submission_id=submission.submission_id,
                field="code",
                start_line=start,
                end_line=end,
            )
            for start, end in ranges
        )

    def compare(
            self,
            first: Submission,
            second: Submission,
            assignment: Assignment,
    ) -> ComparisonResult:
        if first.submission_id == second.submission_id:
            raise ValueError("Нельзя сравнивать идентичные работы")
        if first.assignment_id != second.assignment_id:
            raise ValueError("Работы относятся к разным заданиям")
        if first.assignment_id != assignment.assignment_id:
            raise ValueError("Переданно неверное задание")
        if first.student_id == second.student_id:
            raise ValueError("Работы принадлежат одному студенту")

        template_evidence = (
            self.build_template_evidence(
                first,
                assignment.allowed_template,
            )
            + self.build_template_evidence(
                second,
                assignment.allowed_template,
            )
        )

        try:
            first_ranges = self._cache.get(
                first,
                assignment.allowed_template
            )
            second_ranges = self._cache.get(
                second,
                assignment.allowed_template,
            )
            first_features = frozenset(first_ranges)
            second_features = frozenset(second_ranges)

        except InvalidCodeError as exc:
            return ComparisonResult(
                first_submission_id=first.submission_id,
                second_submission_id=second.submission_id,
                assignment_id=assignment.assignment_id,
                score=None,
                status="invalid_code",
                intersection_size=0,
                union_size=0,
                evidence=(),
                explanation=str(exc),
                template_evidence=template_evidence,
            )
        common_features = first_features & second_features

        intersection_size = len(common_features)
        union_size = len(first_features | second_features)
        score = jaccard_similarity(first_features,
                                   second_features,
                                   )
        if score is None:
            status = "insufficient_data"
            explanation = "Недостаточно признаков сравнения"
        else:
            status = "ok"
            explanation = (
                f"Найдено {intersection_size} общих "
                f"3-грамм из {union_size}"
            )

        evidence = (
            self.build_evidence(
                first.submission_id,
                first_ranges,
                common_features,
            )
            + self.build_evidence(
                second.submission_id,
                second_ranges,
                common_features,
            )
        )

        return ComparisonResult(
            first_submission_id=first.submission_id,
            second_submission_id=second.submission_id,
            assignment_id=assignment.assignment_id,
            score=score,
            status=status,
            intersection_size=intersection_size,
            union_size=union_size,
            evidence=evidence,
            explanation=explanation,
            template_evidence=template_evidence,
        )

    def top_k(
            self,
            submission: Submission,
            candidates: Iterable[Submission],
            assignment: Assignment,
            k: int = 5
            ) -> tuple[ComparisonResult, ...]:
        if k <= 0:
            raise ValueError("k должно быть положительным")
        if submission.assignment_id != assignment.assignment_id:
            raise ValueError("Передано неверное задание")
        results: list[ComparisonResult] = []
        for candidate in candidates:
            if candidate.submission_id == submission.submission_id:
                continue
            if candidate.student_id == submission.student_id:
                continue
            if candidate.assignment_id != submission.assignment_id:
                continue
            result = self.compare(
                submission,
                candidate,
                assignment)
            if result.score is None:
                continue
            results.append(result)
        results.sort(
            key=lambda result: (
                -result.score,
                result.second_submission_id,
            )
        )
        return tuple(results[:k])

    def top_k_indexed(
        self,
        submission: Submission,
        candidates: Iterable[Submission],
        assignment: Assignment,
        index: TokenIndex,
        k: int = 5,
        min_common_tokens: int = 1,
    ) -> tuple[ComparisonResult, ...]:

        candidate_ids = index.find_candidates(
            submission,
            assignment,
            min_common_tokens=min_common_tokens,
        )

        filtered_candidates = (
            candidate
            for candidate in candidates
            if candidate.submission_id in candidate_ids
        )

        return self.top_k(
            submission,
            filtered_candidates,
            assignment,
            k=k,
        )
