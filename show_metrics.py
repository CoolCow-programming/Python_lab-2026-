import asyncio
import json

from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import build_engine
from online_school.execution.metrics import ExecutionMetricsService


async def main() -> None:
    config = DatabaseConfig.from_env()
    engine = build_engine(config)

    try:
        service = ExecutionMetricsService(engine)
        metrics = await service.collect()

        print(
            json.dumps(
                metrics,
                ensure_ascii=False,
                indent=4,
            )
        )

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
