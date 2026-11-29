from __future__ import annotations
from .protocol import Analyzer


class AnalyzerRegistry:
    def __init__(self) -> None:
        self._analyzers: dict[str, Analyzer] = {}

    def register(self, analyzer: Analyzer) -> None:
        if analyzer.analyzer_id in self._analyzers:
            raise ValueError(
                f"Analyzer already registered: {analyzer.analyzer_id}"
            )

        self._analyzers[analyzer.analyzer_id] = analyzer

    def get(self, analyzer_id: str) -> Analyzer:
        try:
            return self._analyzers[analyzer_id]
        except KeyError:
            raise KeyError(
                f"Analyzer not found: {analyzer_id}"
            )from None

    def all(self) -> tuple[Analyzer, ...]:
        return tuple(self._analyzers.values())