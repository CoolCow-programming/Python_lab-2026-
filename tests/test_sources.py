
import json

import pytest

from online_school.adapters.sources import (
    InMemorySource,
    JSONLSource,
)


@pytest.mark.parametrize("source_type", ["memory", "jsonl"])
def test_source_contract(source_type, tmp_path, valid_raw_data):
    if source_type == "memory":
        source = InMemorySource([valid_raw_data])
    else:
        path = tmp_path / "submissions.jsonl"
        path.write_text(
            json.dumps(valid_raw_data, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        source = JSONLSource(path)

    with source.open() as records:
        result = list(records)

    assert len(result) == 1
    assert result[0].line_no == 1
    assert result[0].raw == valid_raw_data
    assert result[0].error is None


def test_memory_source_protects_data():
    raw = {"text": "original"}
    source = InMemorySource([raw])

    raw["text"] = "changed"

    with source.open() as records:
        record = next(records)
        assert record.raw == {"text": "original"}
        record.raw["text"] = "modified"

    with source.open() as records:
        assert next(records).raw == {"text": "original"}


def test_jsonl_source_closes_file(tmp_path):
    path = tmp_path / "submissions.jsonl"
    path.write_text(
        '{"text": "first"}\n{"text": "second"}\n',
        encoding="utf-8",
    )

    source = JSONLSource(path)

    with source.open() as records:
        assert next(records).line_no == 1

    assert source.last_closed is True


def test_jsonl_source_closes_file_on_error(tmp_path):
    path = tmp_path / "submissions.jsonl"
    path.write_text(
        '{"text": "example"}\n',
        encoding="utf-8",
    )

    source = JSONLSource(path)

    with pytest.raises(RuntimeError):
        with source.open() as records:
            next(records)
            raise RuntimeError("Test error")

    assert source.last_closed is True


def test_jsonl_source_handles_invalid_json(tmp_path):
    path = tmp_path / "submissions.jsonl"
    path.write_text(
        'invalid json\n{"text": "valid"}\n',
        encoding="utf-8",
    )

    source = JSONLSource(path)

    with source.open() as records:
        result = list(records)

    assert len(result) == 2
    assert result[0].line_no == 1
    assert result[0].error is not None
    assert result[1].line_no == 2
    assert result[1].error is None
    assert result[1].raw == {"text": "valid"}
