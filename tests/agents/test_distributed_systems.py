from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.distributed_systems import DistributedSystemsAgent
from erboard.agents.distributed_systems.prompt import SYSTEM_PROMPT
from erboard.core.agent import AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.evidence.source_roles import SourceRole
from erboard.llm.mock import MockLLMProvider
from erboard.llm.models import LLMRequest
from erboard.llm.service import LLMService
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.dependencies import AgentDependencyResolver
from erboard.review.state import ReviewState


class RecordingMockLLMProvider(MockLLMProvider):
    last_request: LLMRequest | None = None

    def generate(self, request: LLMRequest):
        self.last_request = request
        return super().generate(request)


def _create_context(
    tmp_path: Path,
    state: ReviewState,
) -> AgentContext:
    return AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=state.repository.files,
        review_state=state,
    )


class TestDistributedSystemsMetadata:
    def test_name(self) -> None:
        agent = DistributedSystemsAgent()
        assert agent.name == "distributed-systems"

    def test_group(self) -> None:
        agent = DistributedSystemsAgent()
        assert agent.group == AgentGroup.RELIABILITY

    def test_dependencies(self) -> None:
        agent = DistributedSystemsAgent()
        assert agent.dependencies == ("repository-analyst",)

    def test_allowed_finding_categories(self) -> None:
        agent = DistributedSystemsAgent()
        assert agent.allowed_finding_categories == frozenset(
            {FindingCategory.DISTRIBUTED_SYSTEMS},
        )

    def test_allowed_categories_alias(self) -> None:
        agent = DistributedSystemsAgent()
        assert agent.allowed_categories == frozenset(
            {FindingCategory.DISTRIBUTED_SYSTEMS},
        )

    def test_tags(self) -> None:
        agent = DistributedSystemsAgent()
        expected = {
            "distributed-systems",
            "network-boundaries",
            "remote-calls",
            "distributed-state",
            "consistency",
            "coordination",
            "concurrency",
            "idempotency",
            "ordering",
            "distributed-transactions",
            "replication",
            "clock-skew",
            "partial-failure",
        }
        assert expected <= agent.tags


class TestDistributedSystemsEvidencePolicy:
    def test_policy(self) -> None:
        agent = DistributedSystemsAgent()
        policy = agent.evidence_policy

        assert policy.include_dependencies is False
        assert policy.include_infrastructure is True
        assert policy.include_ci is False
        assert policy.include_documentation is True
        assert policy.include_tests is True
        assert policy.include_configuration is True

        assert policy.max_files == 30
        assert policy.max_source_lines == 280
        assert policy.source_context_lines == 16

        assert {
            SourceRole.API,
            SourceRole.ENTRYPOINT,
            SourceRole.SERVICE,
            SourceRole.CONFIGURATION,
            SourceRole.INFRASTRUCTURE,
            SourceRole.GENERIC,
        } <= set(policy.source_roles)


class TestDistributedSystemsProviderIndependence:
    def test_agent_does_not_import_provider_sdk(self) -> None:
        source = Path(
            "src/erboard/agents/distributed_systems/agent.py",
        ).read_text(encoding="utf-8")

        assert "google.genai" not in source
        assert "openai" not in source
        assert "ollama" not in source


class TestDistributedSystemsPrompt:
    def test_prompt_contains_core_scope(self) -> None:
        prompt = SYSTEM_PROMPT.lower()

        for term in (
            "network",
            "distributed state",
            "consistency",
            "coordination",
            "idempotency",
            "ordering",
            "distributed transactions",
            "replication",
            "clock",
            "partial",
        ):
            assert term in prompt

    def test_prompt_separates_scalability(self) -> None:
        prompt = SYSTEM_PROMPT.lower()
        assert "scalability asks" in prompt
        assert "distributed systems asks" in prompt

    def test_prompt_separates_reliability(self) -> None:
        prompt = SYSTEM_PROMPT.lower()
        assert "reliability owns" in prompt

    def test_prompt_separates_event_driven_systems(self) -> None:
        prompt = SYSTEM_PROMPT.lower()
        assert "event-driven systems owns" in prompt

    def test_prompt_rejects_generic_advice(self) -> None:
        prompt = SYSTEM_PROMPT.lower()
        assert "do not prescribe distributed technologies" in prompt
        assert "do not invent traffic volumes" in prompt


class TestDistributedSystemsRegistryAndResolution:
    def test_registry_and_plan(self) -> None:
        registry = create_default_agent_registry(MockLLMProvider())
        agent = registry.get("distributed-systems")

        assert isinstance(agent, DistributedSystemsAgent)

        resolver = AgentDependencyResolver(registry.all())
        plan = resolver.resolve(["distributed-systems"])

        assert [item.name for item in plan] == [
            "repository-analyst",
            "distributed-systems",
        ]

        assert agent.dependencies == ("repository-analyst",)
        assert "architecture" not in agent.dependencies
        assert "scalability" not in agent.dependencies
        assert "reliability" not in agent.dependencies
        assert "distributed-systems" in registry.names()


class TestDistributedSystemsExecution:
    def test_structured_findings(self, tmp_path: Path) -> None:
        (tmp_path / "app.py").write_text(
            "import threading\n"
            "lock = threading.Lock()\n\n"
            "def update_balance(account_id, amount):\n"
            "    with lock:\n"
            "        pass\n",
            encoding="utf-8",
        )

        state = ReviewState(
            repository=RepositoryAnalyzer(tmp_path).analyze(),
        )
        state.add_result(
            AgentResult(
                agent_name="repository-analyst",
                summary="Repository baseline.",
            )
        )

        mock_payload = (
            '{"summary": "In-process synchronization does not protect '
            'shared database state across application instances.", '
            '"findings": [{'
            '"category": "distributed-systems", '
            '"severity": "high", '
            '"title": "In-process synchronization does not protect shared state", '
            '"description": "The application uses process-local threading locks to '
            "synchronize database state mutations, but multiple instances "
            'run concurrently.", '
            '"impact": "Concurrent application instances can produce race conditions '
            'and corrupt shared persistent state.", '
            '"recommendation": "Use database-level locking or distributed coordination '
            'to synchronize state mutations across instances.", '
            '"confidence": 0.93, '
            '"evidence_ids": ["ev-7c9d2f4a8b31e612"]'
            "}]}"
        )
        provider = RecordingMockLLMProvider(mock_payload)
        agent = DistributedSystemsAgent(llm=LLMService(provider))

        context = _create_context(tmp_path, state)
        result = agent.run(context)

        assert result.agent_name == "distributed-systems"
        assert len(result.findings) == 1
        assert result.findings[0].category == FindingCategory.DISTRIBUTED_SYSTEMS
        assert result.findings[0].evidence_ids == ["ev-7c9d2f4a8b31e612"]

        validator = FindingValidator()
        validator.validate(
            result,
            allowed_categories=agent.allowed_finding_categories,
            allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
        )

    @pytest.mark.parametrize(
        "disallowed_category",
        [
            FindingCategory.ARCHITECTURE,
            FindingCategory.PERFORMANCE,
            FindingCategory.SCALABILITY,
            FindingCategory.RELIABILITY,
            FindingCategory.SECURITY,
            FindingCategory.CACHING,
            FindingCategory.DATA_ARCHITECTURE,
            FindingCategory.MAINTAINABILITY,
            FindingCategory.CODE_QUALITY,
            FindingCategory.API,
            FindingCategory.TESTING,
            FindingCategory.OBSERVABILITY,
            FindingCategory.DEVOPS,
        ],
    )
    def test_rejects_disallowed_categories(
        self,
        disallowed_category: FindingCategory,
    ) -> None:
        agent = DistributedSystemsAgent()
        invalid_result = AgentResult(
            agent_name="distributed-systems",
            summary="Found a non-distributed-systems issue.",
            findings=[
                Finding(
                    category=disallowed_category,
                    severity=FindingSeverity.HIGH,
                    title="Generic issue",
                    description="Issue description.",
                    impact="Issue impact.",
                    recommendation="Fix issue.",
                    confidence=0.95,
                    evidence_ids=["ev-7c9d2f4a8b31e612"],
                ),
            ],
        )

        validator = FindingValidator()
        with pytest.raises(
            FindingValidationError,
            match="not allowed for this agent",
        ):
            validator.validate(
                invalid_result,
                allowed_categories=agent.allowed_finding_categories,
                allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
            )
