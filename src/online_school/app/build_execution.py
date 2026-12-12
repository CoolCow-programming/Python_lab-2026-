
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from ..adapters.async_analyzer import AsyncAnalyzerAdapter
from ..adapters.job_repository import InMemoryJobRepository
from ..adapters.repository import InMemorySubmissionRepository
from ..adapters.slow_analyzer import SlowAnalyzer

from ..analyzers.declaration import DeclarationAnalyzer
from ..analyzers.length import LengthAnalyzer
from ..analyzers.template import TemplateAnalyzer
from ..analyzers.protocol import AsyncAnalyzer

from ..domain.models import Assignment
from ..domain.service import SubmissionService

from ..execution.executor import JobExecutor
from ..execution.service import AnalysisJobService


@dataclass(frozen=True, slots=True)
class ExecutionApplication:
    repository: InMemorySubmissionRepository
    job_repository: InMemoryJobRepository

    submission_service: SubmissionService
    analysis_job_service: AnalysisJobService

    executor: JobExecutor
    pool: ThreadPoolExecutor

    async def start(self) -> None:
        await self.executor.start()

    async def shutdown(self) -> None:
        await self.executor.shutdown()
        self.pool.shutdown(wait=True)


def build_execution_application(
    assignments: Iterable[Assignment],
    *,
    concurrency_limit: int = 3,
    queue_limit: int = 20,
    timeout: float = 10.0,
) -> ExecutionApplication:
    repository = InMemorySubmissionRepository()
    job_repository = InMemoryJobRepository()

    executor = JobExecutor(
        repository=job_repository,
        concurrency_limit=concurrency_limit,
        queue_limit=queue_limit,
        timeout=timeout,
    )

    assignment_map = {
        assignment.assignment_id: assignment
        for assignment in assignments
    }

    pool = ThreadPoolExecutor(
        max_workers=concurrency_limit,
        thread_name_prefix="analyzer",
    )

    try:
        submission_service = SubmissionService(
            repository,
        )

        analyzers: dict[str, AsyncAnalyzer] = {}

        for analyzer in (
            LengthAnalyzer(),
            TemplateAnalyzer(),
            DeclarationAnalyzer(),
        ):
            adapter = AsyncAnalyzerAdapter(
                analyzer=analyzer,
                executor=pool,
            )

            analyzers[adapter.analyzer_id] = adapter

        slow_analyzer = SlowAnalyzer()

        analyzers[slow_analyzer.analyzer_id] = (
            slow_analyzer
        )

        analysis_job_service = AnalysisJobService(
            repository=repository,
            executor=executor,
            assignments=assignment_map,
            analyzers=analyzers,
        )

        return ExecutionApplication(
            repository=repository,
            job_repository=job_repository,
            submission_service=submission_service,
            analysis_job_service=analysis_job_service,
            executor=executor,
            pool=pool,
        )

    except BaseException:
        pool.shutdown(wait=True)
        raise
