import json
import logging

from online_school.domain.attempt import ExecutionAttempt
from online_school.execution.logging import log_attempt


def test_structured_logging_without_secrets(
    caplog,
    monkeypatch,
):
    monkeypatch.setenv("DB_PASSWORD", "secret-password")
    monkeypatch.setenv("AUTH_TOKENS", "secret-token")

    attempt = ExecutionAttempt(
        job_id="job-1",
        attempt_no=1,
    )

    with caplog.at_level(
        logging.INFO,
        logger="online_school.execution.logging",
    ):
        log_attempt(attempt, "1.0")

    assert len(caplog.records) == 1

    data = json.loads(
        caplog.records[0].getMessage()
    )

    assert data == {
        "correlation_id": "job-1",
        "job_id": "job-1",
        "attempt_no": 1,
        "status": "running",
        "duration_ms": None,
        "error_code": None,
        "analyzer_version": "1.0",
    }

    assert "secret-password" not in caplog.text
    assert "secret-token" not in caplog.text
