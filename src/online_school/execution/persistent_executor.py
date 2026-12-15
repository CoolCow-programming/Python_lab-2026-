import asyncio
import logging
import math

from sqlalchemy.ext.asyncio import AsyncEngine

from .retry import RetryPolicy
from ..domain.attempt import AttemptStatus
from .attempt_service import ExecutionAttemptService
from .errors import FailureKind, classify_error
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
from .logging import log_attempt


logger = logging.getLogger(__name__)


class PersistentJobExecutor:
    def __init__(
        self,
        engine: AsyncEngine,
        *,
        concurrency_limit: int = 3,
        queue_limit: int = 20,
        timeout: float = 10.0,
        retry_policy: RetryPolicy | None = None,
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
        self._retry_policy = (
            retry_policy
            if retry_policy is not None
            else RetryPolicy())
        self._queue: asyncio.Queue[JobRequest] = (
            asyncio.Queue(maxsize=queue_limit)
        )

        self._workers: list[asyncio.Task] = []
        self._running: dict[str, asyncio.Task] = {}
        self._retry_waiters: dict[str, asyncio.Event] = {}

        self._submission_service = JobSubmissionService(
            engine
        )

        self._completion = JobCompletionService(engine)
        self._attempts = ExecutionAttemptService(engine)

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
                logger.error(
                    "Ошибка выполнения задания",
                    extra={
                        "job_id": request.job.job_id,
                        "error_code": "EXECUTOR_ERROR",
                    },
                )

                try:
                    await self._finish(
                        request.job.job_id,
                        JobStatus.FAILED,
                        error="EXECUTOR_ERROR",
                    )

                except Exception:
                    logger.error(
                        "Не удалось сохранить статус задания",
                        extra={
                            "job_id": request.job.job_id,
                            "error_code": "STORAGE_ERROR",
                        },
                    )

            finally:
                self._queue.task_done()

    async def _log_finished_attempt(
        self,
        job_id: str,
        analyzer_version: str,
    ) -> None:
        history = await self._attempts.get_history(job_id)

        if history:
            log_attempt(
                history[-1],
                analyzer_version,
            )

    async def _execute(
        self,
        request: JobRequest,
    ) -> None:
        job_id = request.job.job_id

        while True:
            async with self._state_lock:
                job = await self.get_job(job_id)

                if job is None or job.is_terminal:
                    return

                attempt = await self._attempts.start(job_id)
                log_attempt(
                    attempt,
                    request.analyzer.analyzer_version,
                )

                task = asyncio.create_task(
                    request.analyzer.analyze(
                        request.submission,
                        request.context,
                    )
                )

                self._running[job_id] = task

            failure: Exception | None = None
            timed_out = False

            try:
                done, _ = await asyncio.wait(
                    {task},
                    timeout=self._timeout,
                )

                if not done:
                    timed_out = True
                    failure = TimeoutError(
                        "Превышено время выполнения"
                    )
                    task.cancel()

                elif task.cancelled():
                    await self._finish(
                        job_id,
                        JobStatus.CANCELLED,
                    )
                    return

                else:
                    try:
                        report = task.result()

                    except Exception as error:
                        failure = error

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
                                    attempt_id=attempt.attempt_id,
                                )
                                await self._log_finished_attempt(
                                    job_id,
                                    request.analyzer.analyzer_version,
                                )

                        return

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

            if failure is None:
                return

            failure_kind = classify_error(failure)

            if timed_out:
                error_code = "TIMEOUT"
                attempt_status = AttemptStatus.TIMED_OUT
                job_status = JobStatus.TIMED_OUT

            elif failure_kind == FailureKind.TRANSIENT:
                error_code = "TRANSIENT_ERROR"
                attempt_status = AttemptStatus.FAILED
                job_status = JobStatus.FAILED

            else:
                error_code = "PERMANENT_ERROR"
                attempt_status = AttemptStatus.FAILED
                job_status = JobStatus.FAILED

            async with self._state_lock:
                job = await self.get_job(job_id)

                if job is None or job.is_terminal:
                    return

                if not self._retry_policy.should_retry(
                    failure,
                    attempt.attempt_no,
                ):
                    await self._completion.finish(
                        job_id,
                        job_status,
                        attempt_id=attempt.attempt_id,
                        error=error_code,
                        error_code=error_code,
                    )
                    await self._log_finished_attempt(
                        job_id,
                        request.analyzer.analyzer_version,
                    )
                    return

                await self._attempts.finish(
                    job_id,
                    attempt.attempt_id,
                    attempt_status,
                    error_code=error_code,
                )
                await self._log_finished_attempt(
                    job_id,
                    request.analyzer.analyzer_version,
                )

                delay = self._retry_policy.delay(
                    attempt.attempt_no
                )

                waiter = asyncio.Event()
                self._retry_waiters[job_id] = waiter

            try:
                await asyncio.wait_for(
                    waiter.wait(),
                    timeout=delay,
                )
                return

            except TimeoutError:
                pass

            finally:
                self._retry_waiters.pop(job_id, None)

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

            history = await self._attempts.get_history(job_id)

            active_attempt = next(
                (
                    attempt
                    for attempt in history
                    if attempt.status == AttemptStatus.RUNNING
                ),
                None,
            )

            await self._completion.finish(
                job_id,
                JobStatus.CANCELLED,
            )

            if active_attempt is not None:
                async with transaction(self._engine) as uow:
                    version = await uow.jobs.get_analyzer_version(job_id)

                await self._log_finished_attempt(
                    job_id,
                    version,
                )

            task = self._running.get(job_id)

            if task is not None:
                task.cancel()

            waiter = self._retry_waiters.get(job_id)

            if waiter is not None:
                waiter.set()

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