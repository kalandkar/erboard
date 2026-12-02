from pathlib import Path

from erboard.repository.application_context import detect_application_context
from erboard.repository.dependencies import detect_dependency_manifests
from erboard.repository.documentation import detect_documentation
from erboard.repository.external_docs import detect_external_docs
from erboard.repository.frameworks import detect_frameworks
from erboard.repository.git import collect_git_metadata
from erboard.repository.infrastructure import detect_ci, detect_infrastructure
from erboard.repository.intelligence import RepositoryIntelligence
from erboard.repository.languages import detect_languages
from erboard.repository.scanner import RepositoryScanner
from erboard.repository.scripts import detect_scripts
from erboard.repository.statistics import collect_file_statistics
from erboard.repository.tests import detect_test_files


class RepositoryAnalyzer:
    def __init__(self, repository_path: Path) -> None:
        self.repository_path = repository_path.resolve()

    def analyze(self) -> RepositoryIntelligence:
        scanner = RepositoryScanner(self.repository_path)

        files = scanner.relative_files()

        languages = detect_languages(files)
        frameworks = detect_frameworks(
            self.repository_path,
            files,
        )

        manifests, package_managers = detect_dependency_manifests(
            files,
        )

        infrastructure = detect_infrastructure(files)
        script_files = detect_scripts(files)
        ci = detect_ci(files)
        documentation = detect_documentation(files)
        test_files = detect_test_files(files)
        external_docs_urls = detect_external_docs(
            self.repository_path,
            files,
            repository_name=self.repository_path.name,
        )

        statistics = collect_file_statistics(
            self.repository_path,
            files,
        )

        git_metadata = collect_git_metadata(
            self.repository_path,
        )

        characteristics = {
            "has_tests": bool(test_files),
            "has_documentation": bool(documentation),
            "has_ci": bool(ci),
            "has_infrastructure": bool(infrastructure),
            "has_git": bool(git_metadata.get("is_git_repository")),
        }

        application_context = detect_application_context(
            self.repository_path,
            files=files,
            frameworks=frameworks,
            dependency_manifests=manifests,
        )

        return RepositoryIntelligence(
            repository_path=str(self.repository_path),
            repository_name=self.repository_path.name,
            files=files,
            languages=languages,
            frameworks=frameworks,
            package_managers=package_managers,
            dependency_manifests=manifests,
            infrastructure_files=infrastructure,
            script_files=script_files,
            ci_files=ci,
            documentation_files=documentation,
            test_files=test_files,
            external_docs_urls=external_docs_urls,
            statistics=statistics,
            git=git_metadata,
            characteristics=characteristics,
            application_context=application_context,
        )
