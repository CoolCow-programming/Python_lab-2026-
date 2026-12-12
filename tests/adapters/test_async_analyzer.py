
import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from online_school.adapters.async_analyzer import AsyncAnalyzerAdapter
from online_school.analyzers.length import LengthAnalyzer
from online_school.domain.analysis import AnalysisReport


class BlockingAnalyzer(LengthAnalyzer):
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.thread_id = None

    def analyze(self, submission, context):
        self.thread_id = threading.get_ident()
        self.started.set()

        if not self.release.wait(timeout=5):
            raise TimeoutError("Анализатор не получил сигнал")

        return super().analyze(submission, context)


class BrokenAnalyzer(LengthAnalyzer):
    def analyze(self, submission, context):
        raise RuntimeError("Ошибка анализатора")


@pytest.fixture
def executor():
    with ThreadPoolExecutor(max_workers=1) as pool:
        yield pool


def test_analyzer_metadata(executor):
    analyzer = LengthAnalyzer()
    adapter = AsyncAnalyzerAdapter(analyzer, executor)

    assert adapter.analyzer_id == analyzer.analyzer_id
    assert adapter.analyzer_version == analyzer.analyzer_version


def test_success(executor, valid_submission, analysis_content):
    analyzer = LengthAnalyzer()
    adapter = AsyncAnalyzerAdapter(analyzer, executor)

    expected = analyzer.analyze(valid_submission, analysis_content)
    actual = asyncio.run(
        adapter.analyze(valid_submission, analysis_content)
    )

    assert isinstance(actual, AnalysisReport)

    for field in (
        "submission_id",
        "assignment_id",
        "submission_hash",
        "analyzer_id",
        "analyzer_version",
        "config_hash",
        "findings",
    ):
        assert getattr(actual, field) == getattr(expected, field), field


def test_error(executor, valid_submission, analysis_content):
    adapter = AsyncAnalyzerAdapter(BrokenAnalyzer(), executor)

    with pytest.raises(RuntimeError, match="Ошибка анализатора"):
        asyncio.run(
            adapter.analyze(valid_submission, analysis_content)
        )


def test_non_blocking_execution(
    executor, valid_submission, analysis_content,
):
    async def scenario():
        analyzer = BlockingAnalyzer()
        adapter = AsyncAnalyzerAdapter(analyzer, executor)
        main_thread = threading.get_ident()

        task = asyncio.create_task(
            adapter.analyze(valid_submission, analysis_content)
        )

        try:
            started = await asyncio.to_thread(
                analyzer.started.wait, 2
            )

            assert started
            assert analyzer.thread_id != main_thread
            assert not task.done()
        finally:
            analyzer.release.set()
            report = await asyncio.wait_for(task, timeout=2)

        assert isinstance(report, AnalysisReport)

    asyncio.run(scenario())
