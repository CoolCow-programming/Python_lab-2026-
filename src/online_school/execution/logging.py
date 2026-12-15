import json
import logging

from ..domain.attempt import ExecutionAttempt


logger = logging.getLogger(__name__)


def log_attempt(
    attempt: ExecutionAttempt,
    analyzer_version: str,
) -> None:
    data = {
        "correlation_id": attempt.job_id,
        "job_id": attempt.job_id,
        "attempt_no": attempt.attempt_no,
        "status": attempt.status.value,
        "duration_ms": attempt.duration_ms,
        "error_code": attempt.error_code,
        "analyzer_version": analyzer_version,
    }

    logger.info(
        json.dumps(data, ensure_ascii=False),
        extra=data,
    )