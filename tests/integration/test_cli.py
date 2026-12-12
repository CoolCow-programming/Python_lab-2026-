
import json

import pytest

from online_school.cli import main, import_source
from online_school.app.build import build_application
from online_school.adapters.sources import InMemorySource, JSONLSource


@pytest.fixture
def valid_line(valid_raw_data):
    return json.dumps(valid_raw_data, ensure_ascii=False)


@pytest.fixture
def make_jsonl_file(tmp_path):
    def factory(*lines):
        path = tmp_path / "submissions.jsonl"
        path.write_text(
            "\n".join(lines) + "\n",
            encoding="utf-8",
        )
        return path

    return factory


def test_cli_mixed_data(valid_line, make_jsonl_file, capsys):
    path = make_jsonl_file(valid_line, "{broken json", valid_line)

    exit_code = main(["import", str(path)])
    result = json.loads(capsys.readouterr().out)

    assert exit_code == 1
    assert result["accepted"] == ["sub-001"], result["errors"]
    assert len(result["errors"]) == 1
    assert result["errors"][0]["line_no"] == 2


@pytest.mark.parametrize("source_type", ["memory", "jsonl"])
def test_import_source_contract(
    source_type, valid_raw_data, valid_line, make_jsonl_file,
):
    app = build_application()

    if source_type == "memory":
        source = InMemorySource([valid_raw_data, valid_raw_data])
    else:
        source = JSONLSource(make_jsonl_file(valid_line, valid_line))

    summary = import_source(source, app)

    assert summary.accepted == ["sub-001"]
    assert summary.duplicate == ["sub-001"]
    assert summary.errors == []
    assert len(app.repository) == 1
    assert app.repository.get("sub-001") is not None
