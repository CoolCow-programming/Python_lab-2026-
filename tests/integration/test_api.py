import asyncio
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text


from online_school.adapters.auth import TokenAuthAdapter
from online_school.adapters.db.config import DatabaseConfig
from online_school.adapters.db.engine import build_engine
from online_school.adapters.db.models import (
    submissions,
    analysis_jobs,
    analysis_reports,
    teacher_decisions,
)
from online_school.api.main import create_app
from online_school.domain.models import Assignment
from online_school.domain.principal import Principal, Role

from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine


STUDENT = {"Authorization": "Bearer student-token"}
OTHER_STUDENT = {"Authorization": "Bearer other-student-token"}
TEACHER = {"Authorization": "Bearer teacher-token"}
OTHER_TEACHER = {"Authorization": "Bearer other-teacher-token"}


@pytest.fixture
def api():
    config = DatabaseConfig.from_env()

    if config.database != "online_school_test":
        pytest.fail("Разрешена только тестовая база данных")

    submission_id = str(uuid4())

    auth = TokenAuthAdapter({
        "student-token": Principal(
            user_id="student-1",
            role=Role.STUDENT,
        ),
        "other-student-token": Principal(
            user_id="student-2",
            role=Role.STUDENT,
        ),
        "teacher-token": Principal(
            user_id="teacher-1",
            role=Role.TEACHER,
            assignment_ids=frozenset({"assignment-1"}),
        ),
        "other-teacher-token": Principal(
            user_id="teacher-2",
            role=Role.TEACHER,
            assignment_ids=frozenset({"assignment-2"}),
        ),
    })

    assignment = Assignment(
        assignment_id="assignment-1",
        allowed_template="template-1",
        requirements=("Написать программу на Python",),
    )

    app = create_app(
        assignments=(assignment,),
        config=config,
        auth=auth,
    )

    payload = {
        "schema_version": 1,
        "submission_id": submission_id,
        "student_id": "student-1",
        "assignment_id": "assignment-1",
        "submitted_at": "2026-12-14T12:00:00Z",
        "text": "Тестовая работа",
        "code": "print('Hello')",
        "template_id": "template-1",
        "ai_declaration": {
            "used": False,
            "tool": None,
            "purpose": None,
            "verified_by_student": True,
        },
    }

    async def cleanup():
        engine = build_engine(config)

        try:
            async with engine.begin() as connection:
                database = await connection.scalar(
                    text("SELECT current_database()")
                )

                assert database == "online_school_test"

                job_ids = select(
                    analysis_jobs.c.job_id
                ).where(
                    analysis_jobs.c.submission_id == submission_id
                )

                report_ids = select(
                    analysis_reports.c.report_id
                ).where(
                    analysis_reports.c.job_id.in_(job_ids)
                )

                await connection.execute(
                    delete(teacher_decisions).where(
                        teacher_decisions.c.report_id.in_(report_ids)
                    )
                )

                await connection.execute(
                    delete(analysis_reports).where(
                        analysis_reports.c.job_id.in_(job_ids)
                    )
                )

                await connection.execute(
                    delete(analysis_jobs).where(
                        analysis_jobs.c.submission_id == submission_id
                    )
                )

                await connection.execute(
                    delete(submissions).where(
                        submissions.c.submission_id == submission_id
                    )
                )
        finally:
            await engine.dispose()

    try:
        with TestClient(app) as client:
            yield client, payload
    finally:
        asyncio.run(cleanup())


def create_submission(client, payload):
    response = client.post(
        "/submissions",
        json=payload,
        headers=STUDENT,
    )

    assert response.status_code == 201, response.text

    return payload["submission_id"]


def start_analysis(client, submission_id, key=None):
    response = client.post(
        f"/submissions/{submission_id}/analysis",
        json={
            "analyzer_id": "length",
            "idempotency_key": key or str(uuid4()),
        },
        headers=STUDENT,
    )

    assert response.status_code == 202, response.text

    return response.json()


def wait_job(client, job_id):
    deadline = time.monotonic() + 10

    while time.monotonic() < deadline:
        response = client.get(
            f"/jobs/{job_id}",
            headers=STUDENT,
        )

        assert response.status_code == 200

        job = response.json()

        if job["status"] in {
            "succeeded",
            "failed",
            "cancelled",
            "timed_out",
        }:
            return job

        time.sleep(0.02)

    pytest.fail("Задание не завершилось за 10 секунд")


def test_create_submission(api):
    client, payload = api

    response = client.post(
        "/submissions",
        json=payload,
        headers=STUDENT,
    )

    assert response.status_code == 201
    assert response.json()["status"] == "accepted"


def test_duplicate_submission(api):
    client, payload = api

    create_submission(client, payload)

    response = client.post(
        "/submissions",
        json=payload,
        headers=STUDENT,
    )

    assert response.status_code == 201
    assert response.json()["status"] == "duplicate"


def test_submission_conflict(api):
    client, payload = api

    create_submission(client, payload)

    payload["text"] = "Изменённая работа"

    response = client.post(
        "/submissions",
        json=payload,
        headers=STUDENT,
    )

    assert response.status_code == 409


def test_cannot_submit_other_student_work(api):
    client, payload = api

    response = client.post(
        "/submissions",
        json=payload,
        headers=OTHER_STUDENT,
    )

    assert response.status_code == 403


def test_teacher_cannot_submit(api):
    client, payload = api

    response = client.post(
        "/submissions",
        json=payload,
        headers=TEACHER,
    )

    assert response.status_code == 403


def test_submission_without_token(api):
    client, payload = api

    response = client.post(
        "/submissions",
        json=payload,
    )

    assert response.status_code == 401


def test_invalid_token(api):
    client, payload = api

    response = client.post(
        "/submissions",
        json=payload,
        headers={"Authorization": "Bearer invalid"},
    )

    assert response.status_code == 401


def test_analysis_execution(api):
    client, payload = api

    submission_id = create_submission(client, payload)
    result = start_analysis(client, submission_id)

    assert result["created"] is True

    job = wait_job(client, result["job"]["job_id"])

    assert job["status"] == "succeeded"
    assert job["error"] is None


def test_saved_report(api):
    client, payload = api

    submission_id = create_submission(client, payload)
    result = start_analysis(client, submission_id)

    job = wait_job(client, result["job"]["job_id"])

    assert job["status"] == "succeeded"

    response = client.get(
        f"/submissions/{submission_id}/reports",
        headers=STUDENT,
    )

    assert response.status_code == 200

    reports = response.json()

    assert len(reports) == 1
    assert reports[0]["submission_id"] == submission_id
    assert reports[0]["analyzer_id"] == "length"
    assert reports[0]["config_hash"] == job["config_hash"]


def test_analysis_idempotency(api):
    client, payload = api

    submission_id = create_submission(client, payload)
    key = str(uuid4())

    first = start_analysis(client, submission_id, key)
    second = start_analysis(client, submission_id, key)

    assert first["created"] is True
    assert second["created"] is False
    assert first["job"]["job_id"] == second["job"]["job_id"]


def test_analysis_idempotency_conflict(api):
    client, payload = api

    submission_id = create_submission(client, payload)
    key = str(uuid4())

    start_analysis(client, submission_id, key)

    response = client.post(
        f"/submissions/{submission_id}/analysis",
        json={
            "analyzer_id": "template",
            "idempotency_key": key,
        },
        headers=STUDENT,
    )

    assert response.status_code == 409


@pytest.mark.parametrize(
    "headers, expected",
    [
        (STUDENT, 200),
        (OTHER_STUDENT, 404),
        (TEACHER, 200),
        (OTHER_TEACHER, 404),
        ({}, 401),
    ],
)
def test_report_access(api, headers, expected):
    client, payload = api

    submission_id = create_submission(client, payload)
    result = start_analysis(client, submission_id)

    job = wait_job(client, result["job"]["job_id"])

    assert job["status"] == "succeeded"

    response = client.get(
        f"/submissions/{submission_id}/reports",
        headers=headers,
    )

    assert response.status_code == expected


@pytest.mark.parametrize(
    "headers, expected",
    [
        (STUDENT, 200),
        (OTHER_STUDENT, 404),
        (TEACHER, 200),
        (OTHER_TEACHER, 404),
        ({}, 401),
    ],
)
def test_job_access(api, headers, expected):
    client, payload = api

    submission_id = create_submission(client, payload)
    result = start_analysis(client, submission_id)

    job_id = result["job"]["job_id"]

    response = client.get(
        f"/jobs/{job_id}",
        headers=headers,
    )

    assert response.status_code == expected


def test_cannot_start_other_student_analysis(api):
    client, payload = api

    submission_id = create_submission(client, payload)

    response = client.post(
        f"/submissions/{submission_id}/analysis",
        json={
            "analyzer_id": "length",
            "idempotency_key": str(uuid4()),
        },
        headers=OTHER_STUDENT,
    )

    assert response.status_code == 404


def test_cannot_cancel_other_student_job(api):
    client, payload = api

    submission_id = create_submission(client, payload)
    result = start_analysis(client, submission_id)

    job_id = result["job"]["job_id"]

    response = client.post(
        f"/jobs/{job_id}/cancel",
        headers=OTHER_STUDENT,
    )

    assert response.status_code == 404


def test_cannot_cancel_completed_job(api):
    client, payload = api

    submission_id = create_submission(client, payload)
    result = start_analysis(client, submission_id)

    job_id = result["job"]["job_id"]
    job = wait_job(client, job_id)

    assert job["status"] == "succeeded"

    response = client.post(
        f"/jobs/{job_id}/cancel",
        headers=STUDENT,
    )

    assert response.status_code == 409


def test_unknown_submission(api):
    client, _ = api

    response = client.get(
        f"/submissions/{uuid4()}/reports",
        headers=STUDENT,
    )

    assert response.status_code == 404


def test_unknown_job(api):
    client, _ = api

    response = client.get(
        f"/jobs/{uuid4()}",
        headers=STUDENT,
    )

    assert response.status_code == 404


def test_unknown_analyzer(api):
    client, payload = api

    submission_id = create_submission(client, payload)

    response = client.post(
        f"/submissions/{submission_id}/analysis",
        json={
            "analyzer_id": "unknown",
            "idempotency_key": str(uuid4()),
        },
        headers=STUDENT,
    )

    assert response.status_code == 404


def test_health_database_available(api):
    client, _ = api

    live = client.get("/health/live")
    ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "alive"}

    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}


def test_health_database_unavailable(api, monkeypatch):
    client, _ = api

    def fail_connect(self):
        raise OperationalError(
            None,
            None,
            OSError("Database unavailable"),
        )

    with monkeypatch.context() as patch:
        patch.setattr(
            AsyncEngine,
            "connect",
            fail_connect,
        )

        live = client.get("/health/live")
        ready = client.get("/health/ready")

        assert live.status_code == 200
        assert live.json() == {"status": "alive"}

        assert ready.status_code == 503
        assert ready.json() == {"status": "not_ready"}

    assert client.get("/health/ready").status_code == 200


def create_report_for_decision(client, payload):
    submission_id = create_submission(client, payload)

    result = start_analysis(client, submission_id)
    job_id = result["job"]["job_id"]

    job = wait_job(client, job_id)
    assert job["status"] == "succeeded"

    response = client.get(
        f"/submissions/{submission_id}/reports",
        headers=TEACHER,
    )

    assert response.status_code == 200

    reports = response.json()
    assert len(reports) == 1

    return reports[0]["report_id"]


def test_teacher_decision_workflow(api):
    client, payload = api
    report_id = create_report_for_decision(client, payload)

    url = f"/reports/{report_id}/decisions"

    # Анализатор не создаёт решение автоматически.
    response = client.get(url, headers=TEACHER)

    assert response.status_code == 200
    assert response.json() == []

    # Первое решение преподавателя.
    response = client.post(
        url,
        headers=TEACHER,
        json={
            "outcome": "needs_clarification",
            "rationale": "Требуется пояснение",
        },
    )

    assert response.status_code == 201

    first = response.json()
    assert first["teacher_id"] == "teacher-1"
    assert first["report_id"] == report_id

    # Второе решение не перезаписывает первое.
    response = client.post(
        url,
        headers=TEACHER,
        json={
            "outcome": "no_issue",
            "rationale": "Пояснение принято",
        },
    )

    assert response.status_code == 201

    second = response.json()
    assert first["decision_id"] != second["decision_id"]

    # Студент получает историю решений по своей работе.
    response = client.get(url, headers=STUDENT)

    assert response.status_code == 200
    assert response.json() == [first, second]


def test_teacher_decision_requires_rationale(api):
    client, payload = api
    report_id = create_report_for_decision(client, payload)

    response = client.post(
        f"/reports/{report_id}/decisions",
        headers=TEACHER,
        json={
            "outcome": "policy_violation",
            "rationale": "   ",
        },
    )

    assert response.status_code == 422


def test_teacher_decision_access(api):
    client, payload = api
    report_id = create_report_for_decision(client, payload)

    url = f"/reports/{report_id}/decisions"

    decision = {
        "outcome": "no_issue",
        "rationale": "",
    }

    # Студенты не могут принимать решения.
    for headers in (STUDENT, OTHER_STUDENT):
        response = client.post(
            url,
            headers=headers,
            json=decision,
        )

        assert response.status_code == 403

    # Чужой преподаватель не может принимать решение.
    response = client.post(
        url,
        headers=OTHER_TEACHER,
        json=decision,
    )

    assert response.status_code == 404

    # Чужие пользователи не могут читать решения и отчёты.
    for headers in (OTHER_STUDENT, OTHER_TEACHER):
        response = client.get(url, headers=headers)
        assert response.status_code == 404

        response = client.get(
            f"/submissions/{payload['submission_id']}/reports",
            headers=headers,
        )

        assert response.status_code == 404

    # Неавторизованный пользователь.
    assert client.get(url).status_code == 401

    assert client.post(
        url,
        json=decision,
    ).status_code == 401

    # Запрещённые запросы не создали решений.
    response = client.get(url, headers=TEACHER)

    assert response.status_code == 200
    assert response.json() == []
