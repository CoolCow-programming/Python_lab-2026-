import asyncio

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.config import DatabaseConfig
from ..adapters.db.engine import build_engine
from ..adapters.db.unit_of_work import transaction
from ..adapters.async_analyzer import AsyncAnalyzerAdapter

from ..analyzers.protocol import AsyncAnalyzer
from ..analyzers.length import LengthAnalyzer
from ..analyzers.template import TemplateAnalyzer
from ..analyzers.declaration import DeclarationAnalyzer

from ..domain.models import Assignment
from ..domain.hashing import submission_hash
from ..domain.analysis import (
    AnalysisContext,
    analysis_config_hash,
)
from ..domain.job import JobStatus

from ..execution.executor import JobRequest
from ..execution.completion import JobCompletionService
from ..execution.recovery import JobRecoveryService
from ..execution.persistent_executor import (
    PersistentJobExecutor,
)
from ..execution.submission_service import (
    JobSubmissionResult,
)


@dataclass(frozen=True, slots=True)
class PersistentApplication:
    engine: AsyncEngine
    executor: PersistentJobExecutor
    recovery: JobRecoveryService
    pool: ThreadPoolExecutor
    assignments: dict[str, Assignment]
    analyzers: dict[str, AsyncAnalyzer]

    async def start(self) -> None:
        result = await self.recovery.recover()

        requests = []

        completion = JobCompletionService(
            self.engine
        )

        for item in result.pending:
            job = item.job

            analyzer = self.analyzers.get(
                job.analyzer_id
            )

            error = None

            if analyzer is None:
                error = "Анализатор недоступен"

            elif analyzer.analyzer_version != item.analyzer_version:
                error = "Версия анализатора изменилась"

            elif submission_hash(item.submission) != (
                job.submission_hash
            ):
                error = "Хеш сдачи не совпадает"

            elif item.context.assignment.assignment_id != (
                item.submission.assignment_id
            ):
                error = "Контекст не соответствует сдаче"

            elif analysis_config_hash(
                item.context,
                job.analyzer_id,
                item.analyzer_version,
            ) != job.config_hash:
                error = "Хеш конфигурации не совпадает"

            if error is not None:
                await completion.finish(
                    job.job_id,
                    JobStatus.CANCELLED,
                    error=error,
                )

                continue

            requests.append(
                JobRequest(
                    job=job,
                    submission=item.submission,
                    context=item.context,
                    analyzer=analyzer,
                )
            )

        await self.executor.start(
            recovered=tuple(requests)
        )

    async def submit_analysis(
        self,
        submission_id: str,
        analyzer_id: str,
        idempotency_key: str,
    ) -> JobSubmissionResult:
        async with transaction(self.engine) as uow:
            submission = await uow.submissions.get(
                submission_id
            )

        if submission is None:
            raise KeyError(submission_id)

        assignment = self.assignments.get(
            submission.assignment_id
        )

        if assignment is None:
            raise KeyError(submission.assignment_id)

        analyzer = self.analyzers.get(
            analyzer_id
        )

        if analyzer is None:
            raise KeyError(analyzer_id)

        context = AnalysisContext(
            assignment=assignment
        )

        return await self.executor.submit(
            submission=submission,
            context=context,
            analyzer=analyzer,
            idempotency_key=idempotency_key,
        )

    async def shutdown(self) -> None:
        try:
            await self.executor.shutdown()

        finally:
            try:
                await asyncio.to_thread(
                    self.pool.shutdown,
                    wait=True,
                )

            finally:
                await self.engine.dispose()


def build_persistent_application(
    assignments: Iterable[Assignment],
    *,
    config: DatabaseConfig | None = None,
    concurrency_limit: int = 3,
    queue_limit: int = 20,
    timeout: float = 10.0,
) -> PersistentApplication:
    assignment_map = {
        assignment.assignment_id: assignment
        for assignment in assignments
    }

    if config is None:
        config = DatabaseConfig.from_env()

    pool = ThreadPoolExecutor(
        max_workers=concurrency_limit
    )

    try:
        analyzers: dict[str, AsyncAnalyzer] = {}

        for analyzer in (
            LengthAnalyzer(),
            TemplateAnalyzer(),
            DeclarationAnalyzer(),
        ):
            adapter = AsyncAnalyzerAdapter(
                analyzer,
                pool,
            )

            analyzers[adapter.analyzer_id] = adapter

        engine = build_engine(config)

        executor = PersistentJobExecutor(
            engine,
            concurrency_limit=concurrency_limit,
            queue_limit=queue_limit,
            timeout=timeout,
        )

        recovery = JobRecoveryService(engine)

        return PersistentApplication(
            engine=engine,
            executor=executor,
            recovery=recovery,
            pool=pool,
            assignments=assignment_map,
            analyzers=analyzers,
        )

    except BaseException:
        pool.shutdown(wait=True)
        raise