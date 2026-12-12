
import asyncio
from typing import Literal

from ..domain.analysis import (
    AnalysisContext,
    AnalysisReport,
    Finding,
    make_report,
)
from ..domain.models import Submission


class SlowAnalyzer:
    analyzer_id = "slow"
    analyzer_version = "1.0"

    def __init__(
        self,
        delay: float = 0.0,
        mode: Literal["success", "error", "hang"] = "success",
        release: asyncio.Event | None = None,
    ) -> None:
        if delay < 0:
            raise ValueError("Задержка не может быть отрицательной")

        if mode not in ("success", "error", "hang"):
            raise ValueError("Неизвестный режим анализатора")

        self.delay = delay
        self.mode = mode
        self.release = release
        self.started = asyncio.Event()

    async def analyze(
        self,
        submission: Submission,
        context: AnalysisContext,
    ) -> AnalysisReport:
        self.started.set()

        if self.release is not None:
            await self.release.wait()

        await asyncio.sleep(self.delay)

        if self.mode == "error":
            raise RuntimeError("Ошибка медленного анализатора")

        if self.mode == "hang":
            await asyncio.Event().wait()

        return make_report(
            submission=submission,
            context=context,
            analyzer_id=self.analyzer_id,
            version=self.analyzer_version,
            findings=(
                Finding(
                    kind="rubric_feedback",
                    score=None,
                    evidence=(),
                    explanation="Медленный анализ завершён",
                ),
            ),
        )
