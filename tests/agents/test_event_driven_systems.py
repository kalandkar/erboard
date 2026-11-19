from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.event_driven_systems import EventDrivenSystemsAgent
from erboard.agents.event_driven_systems.prompt import SYSTEM_PROMPT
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


class TestEventDrivenSystemsMetadata:
    def test_name(self) -> None:
        agent = EventDrivenSystemsAgent()
        assert agent.name == "event-driven-systems"

    def test_group(self) -> None:
        agent = EventDrivenSystemsAgent()
        assert agent.group == AgentGroup.RELIABILITY

    def test_dependencies(self) -> None:
        agent = EventDrivenSystemsAgent()
        assert agent.dependencies == ("repository-analyst",)

    def test_allowed_finding_categories(self) -> None:
        agent = EventDrivenSystemsAgent()
        assert agent.allowed_finding_categories == frozenset(
            {FindingCategory.EVENT_DRIVEN_SYSTEMS},
        )

    def test_allowed_categories_alias(self) -> None:
        agent = EventDrivenSystemsAgent()
        assert agent.allowed_categories == frozenset(
            {FindingCategory.EVENT_DRIVEN_SYSTEMS},
        )

    def test_tags(self) -> None:
        agent = EventDrivenSystemsAgent()
        expected = {
            "event-driven-systems",
            "event-contracts",
            "producers",
            "consumers",
            "delivery-semantics",
            "acknowledgements",
            "idempotency",
            "ordering",
            "consumer-groups",
            "partitions",
            "retries",
            "dead-letter",
            "replay",
            "retention",
            "schema-evolution",
            "event-versioning",
            "outbox",
            "inbox",
        }
        assert expected <= agent.tags


class TestEventDrivenSystemsEvidencePolicy:
    def test_policy(self) -> None:
        agent = EventDrivenSystemsAgent()
        policy = agent.evidence_policy

        assert policy.include_dependencies is False
        assert policy.include_infrastructure is True
        assert policy.include_ci is False
        assert policy.include_documentation is True
        assert policy.include_tests is True
        assert policy.include_configuration is True

        assert policy.max_files == 32
        assert policy.max_source_lines == 300
        assert policy.source_context_lines == 16

        assert {
            SourceRole.API,
            SourceRole.ENTRYPOINT,
            SourceRole.SERVICE,
            SourceRole.CONFIGURATION,
            SourceRole.INFRASTRUCTURE,
            SourceRole.GENERIC,
        } <= set(policy.source_roles)


class TestEventDrivenSystemsProviderIndependence:
    def test_agent_does_not_import_provider_sdk(self) -> None:
        source = Path(
            "src/erboard/agents/event_driven_systems/agent.py",
        ).read_text(encoding="utf-8")

        assert "google.genai" not in source
        assert "openai" not in source
        assert "ollama" not in source


class TestEventDrivenSystemsPrompt:
    def test_prompt_contains_core_scope(self) -> None:
        prompt = SYSTEM_PROMPT.lower()

        for term in (
            "event contracts",
            "delivery semantics",
            "idempotency",
            "ordering",
            "partitioning",
            "consumer groups",
            "retries",
            "dead-letter",
            "replay",
            "retention",
            "schema evolution",
            "event versioning",
        ):
            assert term in prompt

    def test_prompt_separates_distributed_systems(self):
        prompt = SYSTEM_PROMPT.lower()
        assert "distributed systems asks" in prompt
        assert "event-driven systems specifically asks" in prompt

    def test_prompt_separates_scalability(self):
        prompt = SYSTEM_PROMPT.lower()
        assert "scalability asks" in prompt

    def test_prompt_rejects_generic_messaging_advice(self):
        prompt = SYSTEM_PROMPT.lower()
        assert "do not report a finding merely because kafka" in prompt
        assert "do not recommend event-driven architecture merely" in prompt
        assert "do not assume exactly-once processing" in prompt


class TestEventDrivenSystemsRegistryAndResolution:
    def test_registry_and_plan(self) -> None:
        registry = create_default_agent_registry(MockLLMProvider())
        agent = registry.get("event-driven-systems")

        assert isinstance(agent, EventDrivenSystemsAgent)

        resolver = AgentDependencyResolver(registry.all())
        plan = resolver.resolve(["event-driven-systems"])

        assert [item.name for item in plan] == [
            "repository-analyst",
            "event-driven-systems",
        ]

        assert agent.dependencies == ("repository-analyst",)
        assert "event-driven-systems" in registry.names()


class TestEventDrivenSystemsExecution:
    def test_structured_findings(self, tmp_path: Path) -> None:
        (tmp_path / "consumer.py").write_text(
            "def on_message(msg):\n    msg.ack()\n    save_to_db(msg.payload)\n",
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
            '{"summary": "Consumer acknowledges event prior to transaction completion.", '
            '"findings": [{'
            '"category": "event-driven-systems", '
            '"severity": "high", '
            '"title": "Consumer commits event before transaction succeeds", '
            '"description": "The event consumer acknowledges the Kafka message before '
            "the database transaction completes, risking lost events if process "
            'terminates prematurely.", '
            '"impact": "Unprocessed events will not be redelivered by the broker, '
            'leading to silent state loss.", '
            '"recommendation": "Acknowledge the message only after the persistent state '
            'transaction has successfully committed.", '
            '"confidence": 0.94, '
            '"evidence_ids": ["ev-7c9d2f4a8b31e612"]'
            "}]}"
        )
        provider = RecordingMockLLMProvider(mock_payload)
        agent = EventDrivenSystemsAgent(llm=LLMService(provider))

        context = _create_context(tmp_path, state)
        result = agent.run(context)

        assert result.agent_name == "event-driven-systems"
        assert len(result.findings) == 1
        assert result.findings[0].category == FindingCategory.EVENT_DRIVEN_SYSTEMS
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
            FindingCategory.DISTRIBUTED_SYSTEMS,
            FindingCategory.CACHING,
            FindingCategory.SECURITY,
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
        agent = EventDrivenSystemsAgent()
        invalid_result = AgentResult(
            agent_name="event-driven-systems",
            summary="Found a non-event-driven-systems issue.",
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
