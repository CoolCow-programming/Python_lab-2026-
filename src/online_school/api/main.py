from collections.abc import Iterable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from ..adapters.auth import TokenAuthAdapter
from ..adapters.db.config import DatabaseConfig
from ..app.build_persistent import (
    build_persistent_application,
)
from ..domain.models import Assignment
from .routes import router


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