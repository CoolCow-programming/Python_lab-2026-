
import json
from pathlib import Path

import pytest

from online_school.adapters.sources import JSONLSource
from online_school.adapters.repository import InMemorySubmissionRepository
from online_school.domain.service import SubmissionService
from online_school.domain.models import Assignment
from online_school.analyzers.comparison import ComprasionService


DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "lab2"


def read_jsonl(filename: str) -> list[dict]:
    with (DATA_DIR / filename).open("r", encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def index_by_id(items, field="submission_id"):
    return {item[field]: item for item in items}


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
    submission_ids = set(index_by_id(submissions))
    pair_ids = set(index_by_id(pairs, "pair_id"))
    provenance_ids = set(index_by_id(provenance))

    assert len(submission_ids) == len(submissions)
    assert len(pair_ids) == len(pairs)
    assert len(provenance_ids) == len(provenance)
    assert submission_ids == provenance_ids


def test_valid_pairs(submissions, pairs):
    by_id = index_by_id(submissions)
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

        key = frozenset((first["submission_id"], second["submission_id"]))

        assert key not in seen
        seen.add(key)


def test_template_pairs(pairs):
    template_pairs = [pair for pair in pairs if pair["template_only"]]

    assert len(template_pairs) >= 5
    assert all(pair["derivation_relation"] is False for pair in template_pairs)


def test_no_family_leakage(provenance):
    families = {
        split: {
            item["family_id"]
            for item in provenance
            if item["split"] == split
        }
        for split in ("tuning", "evaluation")
    }

    assert families["tuning"]
    assert families["evaluation"]
    assert families["tuning"].isdisjoint(families["evaluation"])


def test_parent_relations(provenance):
    by_id = index_by_id(provenance)

    for item in provenance:
        parent_id = item["parent_id"]

        if parent_id is None:
            continue

        parent = by_id[parent_id]

        assert parent_id != item["submission_id"]

        for field in ("family_id", "split", "assignment_id"):
            assert parent[field] == item[field], field


def test_pair_labels(pairs, provenance):
    by_id = index_by_id(provenance)

    for pair in pairs:
        first = by_id[pair["first_submission_id"]]
        second = by_id[pair["second_submission_id"]]

        assert first["split"] == second["split"] == pair["split"]
        assert pair["derivation_relation"] == (
            first["family_id"] == second["family_id"]
        )


def test_corpus_import():
    repository = InMemorySubmissionRepository()
    service = SubmissionService(repository)
    source = JSONLSource(DATA_DIR / "submissions.jsonl")

    accepted = 0

    with source.open() as records:
        for record in records:
            assert record.error is None
            assert service.accept(record.raw).status == "accepted"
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
        first = repository.get(pair["first_submission_id"])
        second = repository.get(pair["second_submission_id"])
        assignment_id = pair["assignment_id"]

        assignment = Assignment(
            assignment_id=assignment_id,
            allowed_template="def solve(numbers):"
            if assignment_id == "task-2" else "",
            requirements=(),
        )

        result = comparison_service.compare(first, second, assignment)
        sources = {item.submission_id: item for item in (first, second)}

        for evidence in result.evidence + result.template_evidence:
            assert evidence.submission_id in sources
            assert evidence.field == "code"

            source = sources[evidence.submission_id]
            line_count = len(source.code.splitlines())

            assert 1 <= evidence.start_line <= evidence.end_line <= line_count
