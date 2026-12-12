
import asyncio

import pytest

from online_school.adapters.slow_analyzer import SlowAnalyzer
from online_school.domain.analysis import AnalysisReport


@pytest.mark.parametrize("kwargs", [
    {"delay": -1},
    {"mode": "unknown"},
])
def test_invalid_configuration(kwargs):
    with pytest.raises(ValueError):
        SlowAnalyzer(**kwargs)


def test_success(valid_submission, analysis_content):
    analyzer = SlowAnalyzer()

    report = asyncio.run(
        analyzer.analyze(valid_submission, analysis_content)
    )

    assert isinstance(report, AnalysisReport)
    assert report.submission_id == valid_submission.submission_id
    assert report.assignment_id == valid_submission.assignment_id
    assert report.analyzer_id == analyzer.analyzer_id
    assert report.analyzer_version == analyzer.analyzer_version
    assert analyzer.started.is_set()


def test_error(valid_submission, analysis_content):
    analyzer = SlowAnalyzer(mode="error")

    with pytest.raises(RuntimeError, match="Ошибка медленного анализатора"):
        asyncio.run(
            analyzer.analyze(valid_submission, analysis_content)
        )


def test_controlled_execution(valid_submission, analysis_content):
    async def scenario():
        release = asyncio.Event()
        analyzer = SlowAnalyzer(release=release)

        task = asyncio.create_task(
            analyzer.analyze(valid_submission, analysis_content)
        )

        await asyncio.wait_for(analyzer.started.wait(), timeout=1)

        assert not task.done()

        release.set()
        report = await asyncio.wait_for(task, timeout=1)

        assert isinstance(report, AnalysisReport)
        assert task.done()

    asyncio.run(scenario())


@pytest.mark.parametrize("mode", ["success", "error", "hang"])
def test_cancellation(valid_submission, analysis_content, mode):
    async def scenario():
        analyzer = SlowAnalyzer(
            mode=mode,
            release=asyncio.Event(),
        )

        task = asyncio.create_task(
            analyzer.analyze(valid_submission, analysis_content)
        )

        await asyncio.wait_for(analyzer.started.wait(), timeout=1)

        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

        assert task.cancelled()

    asyncio.run(scenario())


def test_timeout(valid_submission, analysis_content):
    async def scenario():
        analyzer = SlowAnalyzer(mode="hang")

        task = asyncio.create_task(
            analyzer.analyze(valid_submission, analysis_content)
        )

        await asyncio.wait_for(analyzer.started.wait(), timeout=1)

        with pytest.raises(TimeoutError):
            await asyncio.wait_for(task, timeout=0.05)

        assert task.cancelled()

    asyncio.run(scenario())
