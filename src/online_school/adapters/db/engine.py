from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    create_async_engine,
)

from .config import DatabaseConfig


def build_engine(config: DatabaseConfig) -> AsyncEngine:
    return create_async_engine(
        config.to_url(),
        pool_size=5,
        max_overflow=0,
        pool_pre_ping=True,
        echo=False,
    )


async def check_connection(engine: AsyncEngine) -> bool:
    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT 1")
        )

        return result.scalar_one() == 1
