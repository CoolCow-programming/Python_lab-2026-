
import json
from pathlib import Path

import pytest

from online_school.adapters.sources import JSONLSource
from online_school.adapters.repository import InMemorySubmissionRepository
from online_school.domain.service import SubmissionService
from online_school.domain.models import Assignment
from online_school.analyzers.comparison import ComprasionService

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "lab2"


def read_jsonl(filename: str) -> list[dict]:
    with (DATA_DIR / filename).open(
        "r", encoding="utf-8"
    ) as file:
        return [
            json.loads(line)
            for line in file
            if line.strip()
        ]


@pytest.fixture
def submissions():
    return read_jsonl("submissions.jsonl")


@pytest.fixture
def pairs():
    return read_jsonl("pairs.jsonl")


@pytest.fixture
def provenance():
    return read_jsonl("provenance.jsonl")


def test_corpus_size(submissions, pairs, provenance):
    assert len(submissions) >= 30
    assert len(pairs) >= 40
    assert len(provenance) == len(submissions)


def test_unique_ids(submissions, pairs, provenance):
    submission_ids = {
        item["submission_id"] for item in submissions
    }

    pair_ids = {
        item["pair_id"] for item in pairs
    }

    provenance_ids = {
        item["submission_id"] for item in provenance
    }

    assert len(submission_ids) == len(submissions)
    assert len(pair_ids) == len(pairs)
    assert len(provenance_ids) == len(provenance)
    assert submission_ids == provenance_ids


def test_valid_pairs(submissions, pairs):
    by_id = {
        item["submission_id"]: item
        for item in submissions
    }

    seen = set()

    for pair in pairs:
        first = by_id[pair["first_submission_id"]]
        second = by_id[pair["second_submission_id"]]

        assert first["submission_id"] != second["submission_id"]
        assert first["student_id"] != second["student_id"]

        assert (
            first["assignment_id"]
            == second["assignment_id"]
            == pair["assignment_id"]
        )

        key = frozenset((
            first["submission_id"],
            second["submission_id"],
        ))

        assert key not in seen
        seen.add(key)


def test_template_pairs(pairs):
    template_pairs = [
        pair for pair in pairs
        if pair["template_only"]
    ]

    assert len(template_pairs) >= 5

    for pair in template_pairs:
        assert pair["derivation_relation"] is False


def test_no_family_leakage(provenance):
    tuning_families = {
        item["family_id"]
        for item in provenance
        if item["split"] == "tuning"
    }

    evaluation_families = {
        item["family_id"]
        for item in provenance
        if item["split"] == "evaluation"
    }

    assert tuning_families
    assert evaluation_families

    assert tuning_families.isdisjoint(
        evaluation_families
    )


def test_parent_relations(provenance):
    by_id = {
        item["submission_id"]: item
        for item in provenance
    }

    for item in provenance:
        parent_id = item["parent_id"]

        if parent_id is None:
            continue

        parent = by_id[parent_id]

        assert parent_id != item["submission_id"]
        assert parent["family_id"] == item["family_id"]
        assert parent["split"] == item["split"]
        assert parent["assignment_id"] == item["assignment_id"]


def test_pair_labels(pairs, provenance):
    by_id = {
        item["submission_id"]: item
        for item in provenance
    }

    for pair in pairs:
        first = by_id[pair["first_submission_id"]]
        second = by_id[pair["second_submission_id"]]

        assert (
            first["split"]
            == second["split"]
            == pair["split"]
        )

        same_family = (
            first["family_id"] == second["family_id"]
        )

        assert pair["derivation_relation"] == same_family


def test_corpus_import():
    repository = InMemorySubmissionRepository()
    service = SubmissionService(repository)

    source = JSONLSource(
        DATA_DIR / "submissions.jsonl"
    )

    accepted = 0

    with source.open() as records:
        for record in records:
            assert record.error is None

            result = service.accept(record.raw)

            assert result.status == "accepted"
            accepted += 1

    assert accepted >= 30
    assert len(repository) == accepted
    assert source.last_closed is True


def test_corpus_evidence(submissions, pairs):
    repository = InMemorySubmissionRepository()
    submission_service = SubmissionService(repository)
    comparison_service = ComprasionService()

    for raw in submissions:
        submission_service.accept(raw)

    for pair in pairs:
        first = repository.get(
            pair["first_submission_id"]
        )
        second = repository.get(
            pair["second_submission_id"]
        )

        assignment = Assignment(
            assignment_id=pair["assignment_id"],
            allowed_template=(
                "def solve(numbers):"
                if pair["assignment_id"] == "task-2"
                else ""
            ),
            requirements=(),
        )

        result = comparison_service.compare(
            first, second, assignment
        )

        sources = {
            first.submission_id: first,
            second.submission_id: second,
        }

        for evidence in (
            result.evidence + result.template_evidence
        ):
            assert evidence.submission_id in sources
            assert evidence.field == "code"

            source = sources[evidence.submission_id]
            line_count = len(source.code.splitlines())

            assert 1 <= evidence.start_line
            assert evidence.start_line <= evidence.end_line
            assert evidence.end_line <= line_count
