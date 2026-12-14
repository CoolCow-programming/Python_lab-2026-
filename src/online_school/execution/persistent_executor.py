import asyncio
import logging
import math

from sqlalchemy.ext.asyncio import AsyncEngine

from ..adapters.db.unit_of_work import transaction
from ..analyzers.protocol import AsyncAnalyzer
from ..domain.analysis import AnalysisContext
from ..domain.job import AnalysisJob, JobStatus
from ..domain.models import Submission
from .completion import JobCompletionService
from .executor import JobRequest
from .submission_service import (
    JobSubmissionService,
    JobSubmissionResult,
)


logger = logging.getLogger(__name__)


class PersistentJobExecutor:
    def __init__(
        self,
        engine: AsyncEngine,
        *,
        concurrency_limit: int = 3,
        queue_limit: int = 20,
        timeout: float = 10.0,
    ) -> None:
        if concurrency_limit <= 0:
            raise ValueError(
                "concurrency_limit должен быть больше 0"
            )

        if queue_limit <= 0:
            raise ValueError(
                "queue_limit должен быть больше 0"
            )

        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(
                "timeout должен быть конечным и больше 0"
            )

        self._engine = engine
        self._concurrency_limit = concurrency_limit
        self._timeout = timeout

        self._queue: asyncio.Queue[JobRequest] = (
            asyncio.Queue(maxsize=queue_limit)
        )

        self._workers: list[asyncio.Task] = []
        self._running: dict[str, asyncio.Task] = {}

        self._submission_service = JobSubmissionService(
            engine
        )

        self._completion = JobCompletionService(engine)

        self._submission_lock = asyncio.Lock()
        self._state_lock = asyncio.Lock()

        self._accepting = False
        self._closed = False

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    @property
    def running_count(self) -> int:
        return len(self._running)

    async def start(
        self,
        recovered: tuple[JobRequest, ...] = (),
    ) -> None:
        if self._closed:
            raise RuntimeError("Executor уже закрыт")

        if self._workers:
            return

        for _ in range(self._concurrency_limit):
            worker = asyncio.create_task(
                self._worker()
            )

            self._workers.append(worker)

        for request in recovered:
            await self._queue.put(request)

        self._accepting = True

    async def submit(
        self,
        submission: Submission,
        context: AnalysisContext,
        analyzer: AsyncAnalyzer,
        idempotency_key: str,
    ) -> JobSubmissionResult:
        task = asyncio.create_task(
            self._submit(
                submission,
                context,
                analyzer,
                idempotency_key,
            )
        )

        try:
            return await asyncio.shield(task)

        except asyncio.CancelledError:
            await asyncio.gather(
                task,
                return_exceptions=True,
            )
            raise

    async def _submit(
        self,
        submission: Submission,
        context: AnalysisContext,
        analyzer: AsyncAnalyzer,
        idempotency_key: str,
    ) -> JobSubmissionResult:
        async with self._submission_lock:
            if not self._accepting:
                raise RuntimeError(
                    "Executor не принимает задания"
                )

            result = await self._submission_service.submit(
                submission_id=submission.submission_id,
                analyzer_id=analyzer.analyzer_id,
                analyzer_version=analyzer.analyzer_version, 
                context=context,
                idempotency_key=idempotency_key,
                allow_create=not self._queue.full(),
            )

            if result.created:
                request = JobRequest(
                    job=result.job,
                    submission=submission,
                    context=context,
                    analyzer=analyzer,
                )

                self._queue.put_nowait(request)

            return result

    async def _worker(self) -> None:
        while True:
            request = await self._queue.get()

            try:
                await self._execute(request)

            except asyncio.CancelledError:
                raise

            except Exception:
                logger.exception(
                    "Ошибка выполнения задания %s",
                    request.job.job_id,
                )

                try:
                    await self._finish(
                        request.job.job_id,
                        JobStatus.FAILED,
                        error="Внутренняя ошибка executor",
                    )

                except Exception:
                    logger.exception(
                        "Не удалось сохранить статус задания"
                    )

            finally:
                self._queue.task_done()

    async def _execute(
        self,
        request: JobRequest,
    ) -> None:
        job_id = request.job.job_id

        async with self._state_lock:
            async with transaction(self._engine) as uow:
                job = await uow.jobs.get_for_update(
                    job_id
                )

                if job is None:
                    return

                if job.status != JobStatus.PENDING:
                    return

                running = job.transition(
                    JobStatus.RUNNING
                )

                await uow.jobs.update(
                    running,
                    expected_status=JobStatus.PENDING,
                )

            task = asyncio.create_task(
                request.analyzer.analyze(
                    request.submission,
                    request.context,
                )
            )

            self._running[job_id] = task

        try:
            done, _ = await asyncio.wait(
                {task},
                timeout=self._timeout,
            )

            if not done:
                await self._finish(
                    job_id,
                    JobStatus.TIMED_OUT,
                    error="Превышено время выполнения",
                )

                task.cancel()
                return

            if task.cancelled():
                await self._finish(
                    job_id,
                    JobStatus.CANCELLED,
                )
                return

            try:
                report = task.result()

            except Exception as error:
                await self._finish(
                    job_id,
                    JobStatus.FAILED,
                    error=str(error),
                )

            else:
                async with self._state_lock:
                    job = await self.get_job(job_id)

                    if (
                        job is not None
                        and job.status == JobStatus.RUNNING
                    ):
                        await self._completion.succeed(
                            job_id,
                            report,
                        )

        except asyncio.CancelledError:
            try:
                await self._finish(
                    job_id,
                    JobStatus.CANCELLED,
                )

            finally:
                task.cancel()

            raise

        finally:
            if not task.done():
                task.cancel()

            await asyncio.gather(
                task,
                return_exceptions=True,
            )

            self._running.pop(job_id, None)

    async def _finish(
        self,
        job_id: str,
        status: JobStatus,
        *,
        error: str | None = None,
    ) -> bool:
        async with self._state_lock:
            job = await self.get_job(job_id)

            if job is None or job.is_terminal:
                return False

            if not job.can_transition(status):
                return False

            await self._completion.finish(
                job_id,
                status,
                error=error,
            )

            return True

    async def cancel(self, job_id: str) -> bool:
        async with self._state_lock:
            job = await self.get_job(job_id)

            if job is None or job.is_terminal:
                return False

            await self._completion.finish(
                job_id,
                JobStatus.CANCELLED,
            )

            task = self._running.get(job_id)

            if task is not None:
                task.cancel()

            return True

    async def get_job(
        self,
        job_id: str,
    ) -> AnalysisJob | None:
        async with transaction(self._engine) as uow:
            return await uow.jobs.get(job_id)

    async def get_report(self, job_id: str):
        async with transaction(self._engine) as uow:
            return await uow.reports.get_by_job_id(
                job_id
            )

    async def get_error(
        self,
        job_id: str,
    ) -> str | None:
        async with transaction(self._engine) as uow:
            return await uow.jobs.get_error(job_id)

    async def join(self) -> None:
        await self._queue.join()

    async def shutdown(self) -> None:
        async with self._submission_lock:
            self._accepting = False
            self._closed = True

        await self.join()

        for worker in self._workers:
            worker.cancel()

        await asyncio.gather(
            *self._workers,
            return_exceptions=True,
        )

        self._workers.clear()