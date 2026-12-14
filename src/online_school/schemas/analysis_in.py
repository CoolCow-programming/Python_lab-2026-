from pydantic import (
    BaseModel,
    ConfigDict,
    field_validator,
)


class AnalysisInput(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

    analyzer_id: str
    idempotency_key: str

    @field_validator(
        "analyzer_id",
        "idempotency_key",
    )
    @classmethod
    def check_nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError(
                "Поле не может быть пустым"
            )

        return value