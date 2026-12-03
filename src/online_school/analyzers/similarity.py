def jaccard_similarity(
        first: frozenset[tuple[str, ...]],
        second: frozenset[tuple[str, ...]],
) -> float | None:
    union = first | second
    if not union:
        return None
    intersection = first & second
    return len(intersection) / len(union)
