
import asyncio
from concurrent.futures import Executor

from ..analyzers.protocol import Analyzer
from ..domain.analysis import AnalysisContext, AnalysisReport
from ..domain.models import Submission


class AsyncAnalyzerAdapter:
    def __init__(
        self,
        analyzer: Analyzer,
        executor: Executor,
    ) -> None:
        self._analyzer = analyzer
        self._executor = executor

    @property
    def analyzer_id(self) -> str:
        return self._analyzer.analyzer_id

    @property
    def analyzer_version(self) -> str:
        return self._analyzer.analyzer_version

    async def analyze(
        self,
        submission: Submission,
        context: AnalysisContext,
    ) -> AnalysisReport:
        loop = asyncio.get_running_loop()

        future = loop.run_in_executor(
            self._executor,
            self._analyzer.analyze,
            submission,
            context,
        )

        try:
            return await asyncio.shield(future)

        except asyncio.CancelledError:
            while not future.done():
                try:
                    await asyncio.shield(future)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break

            if not future.cancelled():
                future.exception()

            raise
