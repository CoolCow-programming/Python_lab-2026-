
import json
from pathlib import Path

import pytest
from online_school.cli import main, import_source
from online_school.app.build import build_application
from online_school.adapters.sources import (
    InMemorySource,
    JSONLSource,
)

def test_cli_mixed_data(
    tmp_path: Path,
    valid_raw_data,
    capsys,
):
    file_path = tmp_path / "mixed.jsonl"

    valid_line = json.dumps(
        valid_raw_data,
        ensure_ascii=False,
    )

    file_path.write_text(
        valid_line + "\n"
        + "{broken json\n"
        + valid_line + "\n",
        encoding="utf-8",
    )

    exit_code = main(["import", str(file_path)])

    result = json.loads(capsys.readouterr().out)

    assert exit_code == 1
    assert result["accepted"] == ["sub-001"], result["errors"]
    assert len(result["errors"]) == 1
    assert result["errors"][0]["line_no"] == 2


@pytest.mark.parametrize("source_type", ["memory", "jsonl"])
def test_import_source_contract(
    source_type,
    tmp_path,
    valid_raw_data,
):
    app = build_application()

    if source_type == "memory":
        source = InMemorySource([
            valid_raw_data,
            valid_raw_data,
        ])
    else:
        path = tmp_path / "submissions.jsonl"

        line = json.dumps(
            valid_raw_data,
            ensure_ascii=False,
        )

        path.write_text(
            line + "\n" + line + "\n",
            encoding="utf-8",
        )

        source = JSONLSource(path)

    summary = import_source(source, app)

    assert summary.accepted == ["sub-001"]
    assert summary.duplicate == ["sub-001"]
    assert summary.errors == []
    assert len(app.repository) == 1
    assert app.repository.get("sub-001") is not None
