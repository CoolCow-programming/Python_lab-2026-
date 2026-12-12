
import asyncio
import math
from dataclasses import dataclass
from typing import Protocol

from ..analyzers.protocol import AsyncAnalyzer
from ..domain.analysis import AnalysisContext, AnalysisReport
from ..domain.job import AnalysisJob, JobStatus
from ..domain.models import Submission


class QueueFullError(RuntimeError):
    pass


class JobRepository(Protocol):
    def add(self, job: AnalysisJob) -> None: ...

    def get(self, job_id: str) -> AnalysisJob | None: ...

    def update(self, job: AnalysisJob) -> None: ...


@dataclass(frozen=True, slots=True)
class JobRequest:
    job: AnalysisJob
    submission: Submission
    context: AnalysisContext
    analyzer: AsyncAnalyzer


class JobExecutor:
    def __init__(
        self,
        repository: JobRepository,
        concurrency_limit: int = 3,
        queue_limit: int = 20,
        timeout: float = 10.0,
    ) -> None:
        if concurrency_limit < 1:
            raise ValueError(
                "concurrency_limit должен быть положительным"
            )

        if queue_limit < 1:
            raise ValueError(
                "queue_limit должен быть положительным"
            )

        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(
                "timeout должен быть конечным и положительным"
            )

        self._repository = repository
        self._concurrency_limit = concurrency_limit
        self._timeout = timeout

        self._queue: asyncio.Queue[JobRequest] = asyncio.Queue(
            maxsize=queue_limit,
        )

        self._workers: list[asyncio.Task[None]] = []
        self._running: dict[str, asyncio.Task[AnalysisReport]] = {}

        self._accepting = True

        self._reports: dict[str, AnalysisReport] = {}
        self._errors: dict[str, str] = {}

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    @property
    def running_count(self) -> int:
        return len(self._running)

    def submit(self, request: JobRequest) -> AnalysisJob:
        if not self._accepting:
            raise RuntimeError(
                "Исполнитель не принимает задания"
            )

        if request.job.status != JobStatus.PENDING:
            raise ValueError(
                "Задание должно иметь статус PENDING"
            )

        if self._queue.full():
            raise QueueFullError(
                "Очередь заданий переполнена"
            )

        self._repository.add(request.job)
        self._queue.put_nowait(request)

        return request.job

    async def start(self) -> None:
        if not self._accepting:
            raise RuntimeError("Исполнитель остановлен")

        if self._workers:
            return

        self._workers = [
            asyncio.create_task(
                self._worker(),
                name=f"worker-{i}",
            )
            for i in range(self._concurrency_limit)
        ]

    async def _worker(self) -> None:
        while True:
            request = await self._queue.get()

            try:
                await self._execute(request)
            finally:
                self._queue.task_done()

    def _finish(
        self,
        job_id: str,
        status: JobStatus,
        *,
        report: AnalysisReport | None = None,
        error: str | None = None,
    ) -> bool:
        job = self._repository.get(job_id)

        if job is None or job.is_terminal:
            return False

        updated_job = job.transition(status)

        if report is not None:
            self._reports[job_id] = report

        if error is not None:
            self._errors[job_id] = error

        self._repository.update(updated_job)

        return True

    async def _execute(self, request: JobRequest) -> None:
        job_id = request.job.job_id
        job = self._repository.get(job_id)

        if job is None or job.is_terminal:
            return

        self._repository.update(
            job.transition(JobStatus.RUNNING)
        )

        task = asyncio.create_task(
            request.analyzer.analyze(
                request.submission,
                request.context,
            ),
            name=f"job-{job_id}",
        )

        self._running[job_id] = task

        try:
            done, _ = await asyncio.wait(
                {task},
                timeout=self._timeout,
            )

            if task not in done:
                self._finish(
                    job_id,
                    JobStatus.TIMED_OUT,
                    error=(
                        f"Превышено время выполнения: "
                        f"{self._timeout} с"
                    ),
                )

                task.cancel()

            else:
                self._handle_result(job_id, task)

        except asyncio.CancelledError:
            self._finish(
                job_id,
                JobStatus.CANCELLED,
            )

            task.cancel()
            raise

        finally:
            try:
                await asyncio.gather(
                    task,
                    return_exceptions=True,
                )
            finally:
                self._running.pop(job_id, None)

    def _handle_result(
        self,
        job_id: str,
        task: asyncio.Task[AnalysisReport],
    ) -> None:
        if task.cancelled():
            self._finish(
                job_id,
                JobStatus.CANCELLED,
            )
            return

        error = task.exception()

        if error is not None:
            if not isinstance(error, Exception):
                raise error

            self._finish(
                job_id,
                JobStatus.FAILED,
                error=str(error),
            )
            return

        self._finish(
            job_id,
            JobStatus.SUCCEEDED,
            report=task.result(),
        )

    def cancel(self, job_id: str) -> bool:
        job = self._repository.get(job_id)

        if job is None or job.is_terminal:
            return False

        if job.status == JobStatus.PENDING:
            return self._finish(
                job_id,
                JobStatus.CANCELLED,
            )

        if job.status == JobStatus.RUNNING:
            task = self._running.get(job_id)

            if task is None or task.done():
                return False

            self._finish(
                job_id,
                JobStatus.CANCELLED,
            )

            task.cancel()

            return True

        return False

    def get_job(
        self,
        job_id: str,
    ) -> AnalysisJob | None:
        return self._repository.get(job_id)

    def get_report(
        self,
        job_id: str,
    ) -> AnalysisReport | None:
        return self._reports.get(job_id)

    def get_error(
        self,
        job_id: str,
    ) -> str | None:
        return self._errors.get(job_id)

    async def join(self) -> None:
        await self._queue.join()

    async def shutdown(self) -> None:
        if not self._workers and not self._queue.empty():
            await self.start()

        self._accepting = False

        if not self._workers:
            return

        await self.join()

        for worker in self._workers:
            worker.cancel()

        await asyncio.gather(
            *self._workers,
            return_exceptions=True,
        )

        self._workers.clear()
