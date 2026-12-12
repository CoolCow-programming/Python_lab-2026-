from dataclasses import replace

import pytest

from online_school.domain.models import Submission, Assignment, AIDeclaration
from online_school.analyzers.comparison import ComprasionService
from online_school.analyzers.index import TokenIndex


def make_submission(number, code, *, student=None, assignment_id="task-1"):
    return Submission(
        schema_version=1,
        submission_id=f"sub-{number}",
        student_id=f"student-{number if student is None else student}",
        assignment_id=assignment_id,
        submitted_at="2026-01-01T12:00:00Z",
        text="",
        code=code,
        template_id=None,
        ai_declaration=AIDeclaration(
            used=False, tool=None, purpose=None, verified_by_student=True,
        ),
    )


@pytest.fixture
def assignment():
    return Assignment(
        assignment_id="task-1", allowed_template="", requirements=())


@pytest.fixture
def service():
    return ComprasionService()


def compare_codes(service, assignment, first, second, template=""):
    return service.compare(
        make_submission(1, first),
        make_submission(2, second),
        replace(assignment, allowed_template=template),
    )


def indexed_search(service, assignment, first, candidates, **kwargs):
    index = TokenIndex()
    index.build(candidates, assignment)
    return service.top_k_indexed(
        first, candidates, assignment, index, **kwargs)


@pytest.fixture(params=["baseline", "indexed"])
def search(request, service, assignment):
    def run(first, candidates, **kwargs):
        if request.param == "baseline":
            return service.top_k(first, candidates, assignment, **kwargs)
        return indexed_search(service, assignment, first, candidates, **kwargs)
    return run


@pytest.mark.parametrize(
    "first, second, template, score, status, intersection, union",
    [
        ("x = 1", "x = 1", "", 1.0, "ok", 1, 1),
        ("x = 1", "y = 2", "", 0.0, "ok", 0, 2),
        ("", "", "", None, "insufficient_data", 0, 0),
        ("x =", "x = 1", "", None, "invalid_code", 0, 0),
        ("import math\nprint(math.pi)", "import math\nprint(math.pi)",
         "import math\nprint(math.pi)", None, "insufficient_data", 0, 0),
        ("x = 1 + 2", "y = 1 + 2", "", 0.5, "ok", 2, 4),
    ],
    ids=["identical", "different", "empty",
         "invalid", "template-only", "renamed"],
)
def test_compare_score(service, assignment, first, second, template,
                       score, status, intersection, union):
    result = compare_codes(service, assignment, first, second, template)
    assert (result.score, result.status) == (score, status)
    assert (result.intersection_size,
            result.union_size) == (intersection, union)


@pytest.mark.parametrize(
    "second, assignment_id",
    [
        (make_submission(1, "x = 1"), "task-1"),
        (make_submission(2, "x = 2", student=1), "task-1"),
        (make_submission(2, "x = 1", assignment_id="task-2"), "task-1"),
        (make_submission(2, "x = 1"), "task-2"),
    ],
    ids=["self", "same-student", "different-tasks", "wrong-task"],
)
def test_compare_rejects_invalid_pair(
    service, assignment, second, assignment_id,
):
    first = make_submission(1, "x = 1")
    assignment = replace(assignment, assignment_id=assignment_id)

    if second.submission_id == first.submission_id:
        second = first

    with pytest.raises(ValueError):
        service.compare(first, second, assignment)


def evidence_rows(evidence):
    return [(e.submission_id, e.field,
             e.start_line, e.end_line) for e in evidence]


@pytest.mark.parametrize(
    "first, second, template, score, intersection, lines, template_lines",
    [
        ("x = 25", "\nx = 25", "", 1.0, 1, (1, 2), ()),
        ("x = 1", "y = 2", "", 0.0, 0, (), ()),
        ("import math\nx = 25", "import math\nx = 25", "import math",
         1.0, 1, (2, 2), (1, 1)),
        ("x = 1 + 2", "x = 1 + 2", "", 1.0, 3, (1, 1), ()),
        ("import math\nx = 25", "\nimport math\nx = 25", "import math",
         1.0, 1, (2, 3), (1, 2)),
        ("x = 25", "x = 25", "", 1.0, 1, (1, 1), ()),
        ("import math", "import math", "import math", None, 0, (), (1, 1)),
    ],
    ids=["line-ranges", "no-evidence", "exclude-template", "no-duplicates",
         "template-ranges", "no-template", "only-template"],
)
def test_compare_evidence(service, assignment, first, second, template,
                          score, intersection, lines, template_lines):
    result = compare_codes(service, assignment, first, second, template)
    assert result.score == score
    assert result.intersection_size == intersection
    assert result.status == ("insufficient_data" if score is None else "ok")
    assert evidence_rows(result.evidence) == [
        (f"sub-{i}", "code", line, line) for i, line in enumerate(lines, 1)
    ]
    assert evidence_rows(result.template_evidence) == [
        (f"sub-{i}", "code",
         line, line) for i, line in enumerate(template_lines, 1)
    ]


def ranked(results):
    return [(r.second_submission_id, r.score) for r in results]


@pytest.mark.parametrize("unrelated", ["y = 10", "print('hello')"])
def test_top_k_ranking(search, unrelated):
    first = make_submission(1, "x = 1 + 2")
    candidates = [make_submission(2, unrelated),
                  make_submission(3, "x = 1 + 3"),
                  make_submission(4, "x = 1 + 2")]
    assert ranked(search(first, candidates, k=2)) == [("sub-4", 1.0),
                                                      ("sub-3", 0.5)]


@pytest.mark.parametrize(
    "code, extra_candidates",
    [
        (
            "x = 1",
            [
                make_submission(2, "x = 1", student=1),
                make_submission(3, "x = 1", assignment_id="task-2"),
            ],
        ),
        (
            "x = 10",
            [
                make_submission(2, "x = 10", student=1),
                make_submission(3, "x = 10", assignment_id="task-2"),
            ],
        ),
        (
            "x = 1 + 2",
            [
                make_submission(2, "x = 1 + 2", student=1),
                make_submission(3, "x = 1 + 3", student=1),
            ],
        ),
    ],
    ids=["filter-basic", "filter-alternative", "repeated-versions"],
)
def test_top_k_filters_candidates(search, code, extra_candidates):
    first = make_submission(1, code)
    candidates = [
        first,
        *extra_candidates,
        make_submission(4, code, student=2),
    ]

    assert ranked(search(first, candidates)) == [("sub-4", 1.0)]


@pytest.mark.parametrize("codes", [[], ["x ="]], ids=["empty", "invalid"])
def test_top_k_empty_results(search, codes):
    candidates = [make_submission(i, code) for i, code in enumerate(codes, 2)]
    assert search(make_submission(1, "x = 1"), candidates) == ()


def test_top_k_invalid_k(search):
    with pytest.raises(ValueError):
        search(make_submission(1, "x = 1"), [], k=0)


def test_top_k_equal_scores(search):
    first = make_submission(1, "x = 1")
    candidates = [make_submission(i, first.code) for i in (3, 2)]
    assert ranked(search(first, candidates)) == [("sub-2", 1.0),
                                                 ("sub-3", 1.0)]


def test_compare_uses_cache(service, assignment):
    first, second = (make_submission(i, "x = 25") for i in (1, 2))
    assert len(service._cache) == 0
    result = service.compare(first, second, assignment)
    assert len(service._cache) == 2
    assert service.compare(first, second, assignment) == result
    assert len(service._cache) == 2


def test_indexed_matches_baseline(service, assignment):
    first = make_submission(1, "x = 1 + 2")
    candidates = [make_submission(2, first.code),
                  make_submission(3, "x = 1 + 3"),
                  make_submission(4, "print('hello')")]
    assert indexed_search(service, assignment, first,
                          candidates, k=2) == service.top_k(
        first, candidates, assignment, k=2
    )


def test_indexed_no_candidates(service, assignment):
    first = make_submission(1, "x = 10")
    candidates = [make_submission(2, "print('hello')")]
    assert indexed_search(service, assignment, first, candidates) == ()


def test_indexed_reduces_comparisons(service, assignment, monkeypatch):
    first = make_submission(1, "x = 10")
    candidates = [make_submission(2, first.code),
                  make_submission(3, "print('hello')"),
                  make_submission(4, "pass")]
    original_compare = service.compare
    calls = 0

    def counted_compare(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_compare(*args, **kwargs)

    monkeypatch.setattr(service, "compare", counted_compare)
    service.top_k(first, candidates, assignment)
    assert calls == 3
    calls = 0
    indexed_search(service, assignment, first, candidates)
    assert calls == 1
