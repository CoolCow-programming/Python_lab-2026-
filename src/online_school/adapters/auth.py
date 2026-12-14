import json
import os

from collections.abc import Mapping

from ..domain.principal import Principal, Role


class TokenAuthAdapter:
    def __init__(
        self,
        tokens: Mapping[str, Principal],
    ) -> None:
        self._tokens = dict(tokens)

    def authenticate(
        self,
        token: str,
    ) -> Principal | None:
        return self._tokens.get(token)

    @classmethod
    def from_env(cls) -> "TokenAuthAdapter":
        raw = os.environ.get("AUTH_TOKENS")

        if not raw:
            raise RuntimeError(
                "Переменная AUTH_TOKENS не задана"
            )

        data = json.loads(raw)

        if not isinstance(data, dict) or not data:
            raise ValueError(
                "AUTH_TOKENS должен содержать словарь токенов"
            )

        tokens = {}

        for token, values in data.items():
            if not token.strip():
                raise ValueError("Пустой токен")

            user_id = values["user_id"]

            if not isinstance(user_id, str) or not user_id.strip():
                raise ValueError("Некорректный user_id")

            assignment_ids = values.get(
                "assignment_ids",
                [],
            )

            if not isinstance(assignment_ids, list):
                raise ValueError(
                    "assignment_ids должен быть списком"
                )

            if not all(
                isinstance(item, str) and item.strip()
                for item in assignment_ids
            ):
                raise ValueError(
                    "Некорректный assignment_id"
                )

            tokens[token] = Principal(
                user_id=user_id,
                role=Role(values["role"]),
                assignment_ids=frozenset(
                    assignment_ids
                ),
            )

        return cls(tokens)
    