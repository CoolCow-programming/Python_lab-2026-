import pytest
import copy
from online_school.analyzers.length import (
    LengthAnalyzer,
    nonempty_line_numbers,
    )
from online_school.analyzers.template import (
    TemplateAnalyzer,
    template_ranges,
)
from online_school.analyzers.registry import AnalyzerRegistry
from online_school.adapters.repository import InMemorySubmissionRepository
from online_school.analyzers.service import AnalysisService
from online_school.domain.errors import AnalysisError
from online_school.analyzers.declaration import DeclarationAnalyzer


@pytest.fixture
def make_service():
    def factory(submissions=(), analyzers=()):
        repository = InMemorySubmissionRepository()
        registry = AnalyzerRegistry()

        for submission in submissions:
            repository.add(submission)

        for analyzer in analyzers:
            registry.register(analyzer)

        return AnalysisService(repository, registry)

    return factory


def test_nonempty_line_numbers():
    content = "Первая строка\n\n \n Третья строка\n"
    assert nonempty_line_numbers(content) == (1, 4)


def test_length_analyzer_has_correct_id():
    analyzer = LengthAnalyzer()

    assert analyzer.analyzer_id == "length"
    assert analyzer.analyzer_version == "1.0"


@pytest.mark.parametrize(
    "source,template,expected",
    [
        ("начало\nx = 1\ny = 2\nконец", "x = 1\ny = 2", ((2, 3),)),
        ("x = 1", "y = 2", ()),
        ("x = 1", "", ()),
    ],
    ids=["match", "no_match", "empty_template"],
)
def test_template_ranges(source, template, expected):
    assert template_ranges(source, template) == expected


def test_registry_register_and_get():
    registry = AnalyzerRegistry()
    analyzer = LengthAnalyzer()

    registry.register(analyzer)
    assert registry.get("length") is analyzer


def test_registry_rejects_duplicate_analyzer():
    registry = AnalyzerRegistry()
    registry.register(LengthAnalyzer())

    with pytest.raises(ValueError):
        registry.register(LengthAnalyzer())


def test_registry_returns_all_analyzers():
    registry = AnalyzerRegistry()
    length = LengthAnalyzer()
    template = TemplateAnalyzer()

    registry.register(length)
    registry.register(template)

    assert registry.all() == (length, template)


def test_analysis_service_runs_analyzer(
    valid_submission, analysis_content, make_service,
):
    service = make_service(
        submissions=(valid_submission,),
        analyzers=(LengthAnalyzer(),),
    )

    report = service.run(
        valid_submission.submission_id,
        "length",
        analysis_content,
    )

    assert report.submission_id == valid_submission.submission_id
    assert report.analyzer_id == "length"
    assert report.findings


def test_analysis_service_rejects_missing_submission(
    analysis_content, make_service,
):
    service = make_service(analyzers=(LengthAnalyzer(),))

    with pytest.raises(AnalysisError):
        service.run("missing-id", "length", analysis_content)


def test_analysis_service_rejects_unknown_analyzer(
    valid_submission, analysis_content, make_service,
):
    service = make_service(submissions=(valid_submission,))

    with pytest.raises(AnalysisError):
        service.run(
            valid_submission.submission_id,
            "unknown",
            analysis_content,
        )


def test_analysis_service_handles_analyzer_error(
    valid_submission, analysis_content, make_service,
):
    class BrokenAnalyzer:
        analyzer_id = "broken"
        analyzer_version = "1.0"

        def analyze(self, submission, context):
            raise RuntimeError("Ошибка анализатора")

    service = make_service(
        submissions=(valid_submission,),
        analyzers=(BrokenAnalyzer(),),
    )

    with pytest.raises(AnalysisError) as exc_info:
        service.run(
            valid_submission.submission_id,
            "broken",
            analysis_content,
        )

    assert isinstance(exc_info.value.__cause__, RuntimeError)


def test_declaration_analyzer_reports_ai_usage(
    valid_submission,
    analysis_content,
):
    report = DeclarationAnalyzer().analyze(
        valid_submission,
        analysis_content,
    )

    assert report.analyzer_id == "declaration"
    assert len(report.findings) == 1
    assert "AI" in report.findings[0].explanation


@pytest.mark.parametrize(
    "analyzer_class",
    [LengthAnalyzer, TemplateAnalyzer, DeclarationAnalyzer],
)
def test_analyzer_contract(
    analyzer_class,
    valid_submission,
    analysis_content,
):
    analyzer = analyzer_class()

    report = analyzer.analyze(
        valid_submission,
        analysis_content,
    )

    assert report.report_id
    assert report.submission_id == valid_submission.submission_id
    assert report.assignment_id == analysis_content.assignment.assignment_id
    assert report.analyzer_id == analyzer.analyzer_id
    assert report.analyzer_version == analyzer.analyzer_version
    assert report.submission_hash
    assert report.config_hash
    assert report.findings

    for finding in report.findings:
        for evidence in finding.evidence:
            assert evidence.submission_id == valid_submission.submission_id
            assert evidence.field in ("text", "code")

            content = getattr(valid_submission, evidence.field)
            line_count = len(content.splitlines())

            assert 1 <= evidence.start_line <= evidence.end_line <= line_count


@pytest.mark.parametrize(
    "analyzer_class",
    [LengthAnalyzer, TemplateAnalyzer, DeclarationAnalyzer],
)
def test_analyzer_does_not_modify_submission(
    analyzer_class,
    valid_submission,
    analysis_content,
):

    original = copy.deepcopy(valid_submission)

    analyzer = analyzer_class()
    analyzer.analyze(
        valid_submission,
        analysis_content,
    )

    assert valid_submission == original
