from dataclasses import asdict

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
)

from ..adapters.db.unit_of_work import transaction

from ..app.build_persistent import (
    PersistentApplication,
)

from ..domain.errors import (
    ErrorCode,
    SubmissionError,
)

from ..domain.hashing import submission_hash
from ..domain.principal import Principal

from ..execution.executor import QueueFullError

from ..execution.idempotency import (
    IdempotencyConflictError,
)

from ..schemas.submission_in import SubmissionInput
from ..schemas.analysis_in import AnalysisInput

from .auth import get_principal


router = APIRouter()


def get_application(
    request: Request,
) -> PersistentApplication:
    return request.app.state.application


async def require_submission_access(
    app: PersistentApplication,
    submission_id: str,
    principal: Principal,
):
    async with transaction(app.engine) as uow:
        submission = await uow.submissions.get(
            submission_id
        )

    if (
        submission is None
        or not principal.can_access(submission)
    ):
        raise HTTPException(
            status_code=404,
            detail="Сдача не найдена",
        )

    return submission


async def require_job_access(
    app: PersistentApplication,
    job_id: str,
    principal: Principal,
):
    async with transaction(app.engine) as uow:
        job = await uow.jobs.get(job_id)

        if job is None:
            raise HTTPException(
                status_code=404,
                detail="Задание анализа не найдено",
            )

        submission = await uow.submissions.get(
            job.submission_id
        )

        if (
            submission is None
            or not principal.can_access(submission)
        ):
            raise HTTPException(
                status_code=404,
                detail="Задание анализа не найдено",
            )

    return job


@router.post("/submissions", status_code=201)
async def create_submission(
    body: SubmissionInput,
    request: Request,
    principal: Principal = Depends(get_principal),
):
    app = get_application(request)

    try:
        submission = body.to_domain()

    except SubmissionError as error:
        raise HTTPException(
            status_code=422,
            detail=error.message,
        ) from error

    if not principal.can_submit(submission):
        raise HTTPException(
            status_code=403,
            detail="Нельзя отправлять чужую сдачу",
        )

    if submission.assignment_id not in app.assignments:
        raise HTTPException(
            status_code=404,
            detail="Задание не найдено",
        )

    digest = submission_hash(submission)

    try:
        async with transaction(app.engine) as uow:
            await uow.submissions.add(submission)

    except SubmissionError as error:
        if error.code != ErrorCode.CONFLICT:
            raise HTTPException(
                status_code=422,
                detail=error.message,
            ) from error

        async with transaction(app.engine) as uow:
            previous = await uow.submissions.get(
                submission.submission_id
            )

        if (
            previous is None
            or not principal.can_access(previous)
        ):
            raise HTTPException(
                status_code=409,
                detail="Идентификатор недоступен",
            ) from error

        if submission_hash(previous) != digest:
            raise HTTPException(
                status_code=409,
                detail="Для новой версии нужен новый id",
            ) from error

        return {
            "status": "duplicate",
            "submission_id": submission.submission_id,
            "content_hash": digest,
        }

    return {
        "status": "accepted",
        "submission_id": submission.submission_id,
        "content_hash": digest,
    }


@router.post(
    "/submissions/{submission_id}/analysis",
    status_code=202,
)
async def start_analysis(
    submission_id: str,
    body: AnalysisInput,
    request: Request,
    principal: Principal = Depends(get_principal),
):
    app = get_application(request)

    await require_submission_access(
        app,
        submission_id,
        principal,
    )

    try:
        result = await app.submit_analysis(
            submission_id=submission_id,
            analyzer_id=body.analyzer_id,
            idempotency_key=body.idempotency_key,
        )

    except KeyError as error:
        raise HTTPException(
            status_code=404,
            detail="Сдача, задание или анализатор не найдены",
        ) from error

    except IdempotencyConflictError as error:
        raise HTTPException(
            status_code=409,
            detail="Конфликт ключа идемпотентности",
        ) from error

    except QueueFullError as error:
        raise HTTPException(
            status_code=503,
            detail=str(error),
        ) from error

    return {
        "created": result.created,
        "job": asdict(result.job),
    }


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
):
    app = get_application(request)

    await require_job_access(
        app,
        job_id,
        principal,
    )

    async with transaction(app.engine) as uow:
        job = await uow.jobs.get_for_update(job_id)

        if job is None:
            raise HTTPException(
                status_code=404,
                detail="Задание анализа не найдено",
            )

        error = await uow.jobs.get_error(job_id)

    return {
        **asdict(job),
        "error": error,
    }


@router.get(
    "/submissions/{submission_id}/reports"
)
async def get_reports(
    submission_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
):
    app = get_application(request)

    await require_submission_access(
        app,
        submission_id,
        principal,
    )

    async with transaction(app.engine) as uow:
        reports = await uow.reports.get_by_submission_id(
            submission_id
        )

    return [
        asdict(report)
        for report in reports
    ]


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
):
    app = get_application(request)

    await require_job_access(
        app,
        job_id,
        principal,
    )

    cancelled = await app.executor.cancel(job_id)

    if not cancelled:
        raise HTTPException(
            status_code=409,
            detail="Задание уже завершено",
        )

    updated = await app.executor.get_job(job_id)

    return {
        "cancelled": True,
        "job": asdict(updated),
    }