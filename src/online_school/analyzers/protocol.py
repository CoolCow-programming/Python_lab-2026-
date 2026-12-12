from __future__ import annotations
from typing import Protocol
from ..domain.models import Submission
from ..domain.analysis import AnalysisContext, AnalysisReport


class Analyzer(Protocol):
    @property
    def analyzer_id(self) -> str: ...
    @property
    def analyzer_version(self) -> str: ...

    def analyze(self,
                submission: Submission,
                context: AnalysisContext
                ) -> AnalysisReport: ...


class AsyncAnalyzer(Protocol):
    @property
    def analyzer_id(self) -> str: ...

    @property
    def analyzer_version(self) -> str: ...

    async def analyze(
        self,
        submission: Submission,
        context: AnalysisContext,
    ) -> AnalysisReport: ...
