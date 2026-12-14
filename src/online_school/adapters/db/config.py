import os
from dataclasses import dataclass, field

from sqlalchemy import URL


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    password: str = field(repr=False)
    host: str = "localhost"
    port: int = 5432
    database: str = "online_school"
    username: str = "online_school_user"

    @classmethod
    def from_env(cls) -> "DatabaseConfig":
        password = os.environ.get("DB_PASSWORD")

        if not password:
            raise ValueError(
                "Не задана переменная окружения DB_PASSWORD"
            )

        return cls(
            password=password,
            host=os.environ.get("DB_HOST", "localhost"),
            port=int(os.environ.get("DB_PORT", "5432")),
            database=os.environ.get(
                "DB_NAME", "online_school"
            ),
            username=os.environ.get(
                "DB_USER", "online_school_user"
            ),
        )

    def to_url(self) -> URL:
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.username,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.database,
        )
