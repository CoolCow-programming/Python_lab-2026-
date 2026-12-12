import pytest

from online_school.domain.models import Assignment
from online_school.domain.job import AnalysisJob
from online_school.domain.analysis import AnalysisContext
from online_school.domain.validation import parse_submission


@pytest.fixture
def valid_raw_data():
    return {
        "schema_version": 1,
        "submission_id": "sub-001",
        "student_id": "student-001",
        "assignment_id": "assignment-01",
        "submitted_at": "2026-09-01T10:01:00+03:00",
        "text": "Текст",
        "code": "print('Hello world')",
        "template_id": "template-01",
        "ai_declaration": {
            "used": False,
            "tool": None,
            "purpose": None,
            "verified_by_student": True
        }
    }


@pytest.fixture
def valid_submission(valid_raw_data):
    return parse_submission(valid_raw_data)


@pytest.fixture
def analysis_content():
    assignment = Assignment(
        assignment_id="assignment-01",
        allowed_template="print('Hello world')",
        requirements=("Выполнить задание",),
    )
    return AnalysisContext(assignment=assignment)


@pytest.fixture
def make_job():
    def factory(**kwargs):
        defaults = {
            "job_id": "job-1",
            "submission_id": "sub-1",
            "submission_hash": "submission-hash",
            "analyzer_id": "test-analyzer",
            "config_hash": "config-hash",
        }
        return AnalysisJob(**(defaults | kwargs))

    return factory


@pytest.fixture
def job(make_job):
    return make_job()
