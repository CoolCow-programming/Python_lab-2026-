import asyncio

from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import (
    build_engine,
    check_connection,
)


async def main() -> None:
    config = DatabaseConfig.from_env()
    engine = build_engine(config)

    try:
        connected = await check_connection(engine)

        if not connected:
            raise RuntimeError(
                "Проверка подключения не пройдена"
            )

        print("PostgreSQL connection: OK")
        print(f"Host: {config.host}")
        print(f"Port: {config.port}")
        print(f"Database: {config.database}")
        print(f"User: {config.username}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())