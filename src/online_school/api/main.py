from collections.abc import Iterable
from contextlib import asynccontextmanager

import asyncio
import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ..adapters.auth import TokenAuthAdapter
from ..adapters.db.config import DatabaseConfig
from ..app.build_persistent import (
    build_persistent_application,
)
from ..domain.models import Assignment
from .routes import router

logger = logging.getLogger(__name__)
logging.getLogger("online_school.execution").setLevel(logging.INFO)


def create_app(
    assignments: Iterable[Assignment],
    *,
    config: DatabaseConfig | None = None,
    concurrency_limit: int = 3,
    queue_limit: int = 20,
    timeout: float = 10.0,
    auth: TokenAuthAdapter | None = None,
) -> FastAPI:
    assignments = tuple(assignments)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logging.basicConfig(
            level=logging.INFO,
            format="%(message)s",
        )
        application = build_persistent_application(
            assignments,
            config=config,
            concurrency_limit=concurrency_limit,
            queue_limit=queue_limit,
            timeout=timeout,
        )

        app.state.auth = (
            auth
            if auth is not None
            else TokenAuthAdapter.from_env()
        )

        app.state.application = application

        try:
            await application.start()
            yield

        finally:
            await application.shutdown()

    app = FastAPI(
        title="Online School API",
        description="API приёма и анализа учебных работ",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.get("/health/live")
    async def liveness():
        return {"status": "alive"}

    @app.get("/health/ready")
    async def readiness():
        application = getattr(
            app.state,
            "application",
            None,
        )

        if application is None:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready"},
            )

        try:
            async with asyncio.timeout(2.0):
                async with application.engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))

        except (SQLAlchemyError, OSError, TimeoutError):
            logger.warning(
                "База данных недоступна",
                extra={"error_code": "DATABASE_UNAVAILABLE"},
            )

            return JSONResponse(
                status_code=503,
                content={"status": "not_ready"},
            )

        return {"status": "ready"}

    app.include_router(router)

    return app


app = create_app(
    assignments=(
        Assignment(
            assignment_id="assignment-1",
            allowed_template="template-1",
            requirements=(
                "Написать программу на Python",
                "Проверить корректность решения",
            ),
        ),
    ),
)