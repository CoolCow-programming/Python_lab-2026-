from ..domain.models import Submission
from ..domain.hashing import submission_hash, stable_hash
from .features import extract_feature_ranges


class FeatureCache:
    def __init__(self):
        self._items: dict[
            tuple[str, str],
            dict[
                    tuple[str, ...],
                    tuple[tuple[int, int], ...]
                           ],] = {}

    def get(
            self,
            submission: Submission,
            template: str = "",
    ) -> dict[tuple[str, ...], tuple[tuple[int, int], ...]]:
        config_hash = stable_hash({
            "analyzer": "token_ngrams",
            "version": 1,
            "n": 3,
            "template": template,
        })
        key = (
            submission_hash(submission),
            config_hash,
        )
        if key not in self._items:
            self._items[key] = extract_feature_ranges(
                submission.code,
                template,
            )
        return self._items[key]

    def __len__(self):
        return len(self._items)

    def clear(self) -> None:
        self._items.clear()
