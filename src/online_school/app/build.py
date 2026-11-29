from dataclasses import dataclass

from ..adapters.repository import InMemorySubmissionRepository
from ..domain.service import SubmissionService
from ..analyzers.registry import AnalyzerRegistry
from ..analyzers.service import AnalysisService
from ..analyzers.length import LengthAnalyzer
from ..analyzers.template import TemplateAnalyzer
from ..analyzers.declaration import DeclarationAnalyzer


@dataclass(frozen=True)
class Application:
    repository: InMemorySubmissionRepository
    submission_service: SubmissionService
    analyzer_registry: AnalyzerRegistry
    analysis_service: AnalysisService


def build_application() -> Application:
    repo = InMemorySubmissionRepository()

    submission_service = SubmissionService(repo)

    registry = AnalyzerRegistry()
    registry.register(LengthAnalyzer())
    registry.register(TemplateAnalyzer())
    registry.register(DeclarationAnalyzer())

    analysis_service = AnalysisService(repo, registry)

    return Application(
        repository=repo,
        submission_service=submission_service,
        analyzer_registry=registry,
        analysis_service=analysis_service,
    )
