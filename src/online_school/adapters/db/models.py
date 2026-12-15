from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB


metadata = MetaData(
    naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


submissions = Table(
    "submissions",
    metadata,
    Column("submission_id", Text, primary_key=True),
    Column("student_id", Text, nullable=False, index=True),
    Column("assignment_id", Text, nullable=False, index=True),
    Column("submission_hash", String(64), nullable=False),
    Column("payload", JSONB, nullable=False),
)


analysis_jobs = Table(
    "analysis_jobs",
    metadata,
    Column("job_id", Text, primary_key=True),
    Column(
        "submission_id",
        Text,
        ForeignKey("submissions.submission_id"),
        nullable=False,
        index=True,
    ),
    Column("submission_hash", String(64), nullable=False),
    Column("analyzer_id", Text, nullable=False),
    Column("analyzer_version", Text, nullable=False),
    Column("config_hash", String(64), nullable=False),
    Column("context", JSONB, nullable=False),
    Column("idempotency_key", Text, nullable=False, unique=True),
    Column("status", Text, nullable=False),
    Column("attempt_no", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=True),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("error", Text, nullable=True),
    CheckConstraint(
        "status IN ("
        "'pending', 'running', 'succeeded', "
        "'failed', 'cancelled', 'timed_out'"
        ")",
        name="valid_status",
    ),
    CheckConstraint(
        "attempt_no >= 1",
        name="positive_attempt_no",
    ),
    UniqueConstraint(
        "submission_id",
        "analyzer_id",
        "config_hash",
        "attempt_no",
        name="uq_analysis_jobs_attempt",
    ),
)


analysis_reports = Table(
    "analysis_reports",
    metadata,
    Column("report_id", Text, primary_key=True),
    Column(
        "job_id",
        Text,
        ForeignKey("analysis_jobs.job_id"),
        nullable=False,
        unique=True,
    ),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("payload", JSONB, nullable=False),
)

execution_attempts = Table(
    "execution_attempts",
    metadata,
    Column("attempt_id", Text, primary_key=True),
    Column(
        "job_id",
        Text,
        ForeignKey("analysis_jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("attempt_no", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("error_code", Text, nullable=True),
    CheckConstraint(
        "attempt_no >= 1",
        name="positive_attempt_no",
    ),
    CheckConstraint(
        "status IN ("
        "'running', 'succeeded', 'failed', "
        "'timed_out', 'cancelled', 'interrupted'"
        ")",
        name="valid_status",
    ),
    CheckConstraint(
        "(status = 'running' AND finished_at IS NULL) OR "
        "(status <> 'running' AND finished_at IS NOT NULL)",
        name="valid_finished_at",
    ),
    CheckConstraint(
        "finished_at IS NULL OR finished_at >= started_at",
        name="valid_duration",
    ),
    UniqueConstraint(
        "job_id",
        "attempt_no",
        name="uq_execution_attempts_job_attempt",
    ),
)
teacher_decisions = Table(
    "teacher_decisions",
    metadata,
    Column("decision_id", Text, primary_key=True),
    Column(
        "report_id",
        Text,
        ForeignKey("analysis_reports.report_id"),
        nullable=False,
        index=True,
    ),
    Column("teacher_id", Text, nullable=False),
    Column("outcome", Text, nullable=False),
    Column("rationale", Text, nullable=False),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
    ),
    CheckConstraint(
        "outcome IN "
        "('no_issue', 'needs_clarification', 'policy_violation')",
        name="ck_teacher_decisions_outcome",
    ),
    CheckConstraint(
        "outcome <> 'policy_violation' "
        "OR length(btrim(rationale)) > 0",
        name="ck_teacher_decisions_rationale",
    ),
)