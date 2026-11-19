from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.ai_llm_engineering import AiLlmEngineeringAgent
from erboard.agents.ai_llm_engineering.prompt import (
    AI_LLM_ENGINEERING_REVIEW_PROMPT,
)
from erboard.agents.defaults import create_default_agent_registry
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

# Alias for compatibility with prompt specification
build_agent_registry = create_default_agent_registry


class RecordingMockLLMProvider(MockLLMProvider):
    last_request: LLMRequest | None = None

    def generate(self, request: LLMRequest):
        self.last_request = request
        return super().generate(request)


def _create_context(tmp_path: Path, state: ReviewState) -> AgentContext:
    return AgentContext(
        repository_path=str(tmp_path),
        repository_name=tmp_path.name,
        files=state.repository.files,
        review_state=state,
    )


def test_ai_llm_engineering_agent_identity():
    agent = AiLlmEngineeringAgent()

    assert agent.name == "ai-llm-engineering"
    assert agent.dependencies == ("repository-analyst",)


def test_ai_llm_engineering_agent_name():
    agent = AiLlmEngineeringAgent()
    assert agent.name == "ai-llm-engineering"


def test_ai_llm_engineering_agent_depends_on_repository_analyst():
    agent = AiLlmEngineeringAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_ai_llm_engineering_agent_description():
    agent = AiLlmEngineeringAgent()
    assert len(agent.description) > 0
    assert "ai" in agent.description.lower() or "llm" in agent.description.lower()
    assert agent.group == AgentGroup.AI_LLM_ENGINEERING
    assert "ai-llm-engineering" in agent.tags
    assert "ai" in agent.tags
    assert "llm" in agent.tags
    assert "prompts" in agent.tags


def test_ai_llm_engineering_agent_allows_only_ai_llm_engineering():
    agent = AiLlmEngineeringAgent()

    assert agent.allowed_categories == {
        FindingCategory.AI_LLM_ENGINEERING,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.AI_LLM_ENGINEERING},
    )


def test_ai_llm_engineering_agent_is_registered():
    agents = build_agent_registry()

    matches = [agent for agent in agents if agent.name == "ai-llm-engineering"]

    assert len(matches) == 1


def test_ai_llm_engineering_prompt_covers_core_ai_areas():
    prompt = AI_LLM_ENGINEERING_REVIEW_PROMPT

    assert "model" in prompt.lower()
    assert "prompt" in prompt.lower()
    assert "structured output" in prompt.lower()
    assert "tool" in prompt.lower()
    assert "retrieval" in prompt.lower()
    assert "embedding" in prompt.lower()
    assert "agent" in prompt.lower()
    assert "token" in prompt.lower()
    assert "evaluation" in prompt.lower()


def test_ai_llm_engineering_prompt_enforces_technology_neutrality():
    prompt = AI_LLM_ENGINEERING_REVIEW_PROMPT

    assert "OpenAI" in prompt
    assert "LangChain" in prompt
    assert "use RAG" in prompt
    assert "Do not require OpenAI" in prompt
    assert "Do not report the absence of a particular AI framework" in prompt


def test_ai_llm_engineering_prompt_defines_specialist_boundaries():
    prompt = AI_LLM_ENGINEERING_REVIEW_PROMPT

    assert "Security reviews general security vulnerabilities" in prompt
    assert "Performance reviews general application/system performance" in prompt
    assert "Product Engineering reviews product/domain behavior" in prompt


def test_ai_llm_engineering_agent_evidence_policy():
    agent = AiLlmEngineeringAgent()
    policy = agent.evidence_policy

    assert policy.include_documentation is True
    assert policy.include_configuration is True
    assert policy.include_tests is True
    assert policy.include_infrastructure is False
    assert policy.include_ci is False
    assert policy.include_dependencies is False
    assert policy.max_files == 24
    assert policy.max_source_lines == 200
    assert policy.source_context_lines == 12
    assert SourceRole.API in policy.source_roles
    assert SourceRole.ENTRYPOINT in policy.source_roles
    assert SourceRole.SERVICE in policy.source_roles
    assert SourceRole.CONFIGURATION in policy.source_roles


def test_ai_llm_engineering_agent_provider_agnostic():
    import erboard.agents.ai_llm_engineering.agent as ai_module

    source = Path(ai_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_ai_llm_engineering_agent_run_produces_structured_findings(
    tmp_path: Path,
):
    (tmp_path / "rag_pipeline.py").write_text(
        "class RAGPipeline:\n"
        "    def query(self, prompt: str):\n"
        "        # Unbounded loop without max iteration check\n"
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

    provider = RecordingMockLLMProvider(
        """
        {
          "summary": "Agent workflow lacks iteration limits and timeout handling.",
          "findings": [
            {
              "category": "ai_llm_engineering",
              "severity": "high",
              "title": "Unbounded iteration loop in agent execution pipeline",
              "description": "Agent loop runs without iteration count or timeout guard.",
              "impact": "Unbounded token consumption and infinite loops on failure.",
              "recommendation": "Enforce explicit iteration limits and cancellation timeouts.",
              "confidence": 0.94,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = AiLlmEngineeringAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "ai-llm-engineering"
    assert result.summary == ("Agent workflow lacks iteration limits and timeout handling.")
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.AI_LLM_ENGINEERING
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
        FindingCategory.RELIABILITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.SECURITY,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
        FindingCategory.DEVOPS,
        FindingCategory.PRODUCTION_READINESS,
        FindingCategory.INFRASTRUCTURE_COST,
        FindingCategory.CACHING,
        FindingCategory.DOCUMENTATION,
        FindingCategory.DEVELOPER_EXPERIENCE,
        FindingCategory.PRODUCT_ENGINEERING,
        FindingCategory.FRONTEND_ENGINEERING,
    ],
)
def test_ai_llm_engineering_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
):
    agent = AiLlmEngineeringAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="ai-llm-engineering",
        summary="Found non-AI issue.",
        findings=[
            Finding(
                category=disallowed_category,
                severity=FindingSeverity.MEDIUM,
                title="Generic issue",
                description="Issue description.",
                impact="Impact description.",
                recommendation="Fix recommendation.",
                confidence=0.8,
                evidence_ids=["ev-7c9d2f4a8b31e612"],
            ),
        ],
    )

    with pytest.raises(
        FindingValidationError,
        match="not allowed for this agent",
    ):
        validator.validate(
            invalid_result,
            allowed_categories=agent.allowed_finding_categories,
            allowed_evidence_ids={"ev-7c9d2f4a8b31e612"},
        )


def test_ai_llm_engineering_agent_registry_and_dependency_resolution():
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("ai-llm-engineering")
    assert isinstance(agent, AiLlmEngineeringAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only ai-llm-engineering resolves to repo_analyst and ai-llm-engineering
    plan = resolver.resolve(["ai-llm-engineering"])
    assert [a.name for a in plan] == ["repository-analyst", "ai-llm-engineering"]

    # Sibling specialists are not dependencies of each other
    assert agent.dependencies == ("repository-analyst",)
    assert "security" not in agent.dependencies
    assert "architecture" not in agent.dependencies
    assert "performance" not in agent.dependencies
    assert "reliability" not in agent.dependencies
    assert "caching" not in agent.dependencies
    assert "data-architecture" not in agent.dependencies
    assert "dependency-security" not in agent.dependencies
    assert "testing" not in agent.dependencies
    assert "observability" not in agent.dependencies
    assert "devops" not in agent.dependencies
    assert "production-readiness" not in agent.dependencies
    assert "infrastructure-cost" not in agent.dependencies
    assert "documentation" not in agent.dependencies
    assert "developer-experience" not in agent.dependencies
    assert "product-engineering" not in agent.dependencies
    assert "frontend-engineering" not in agent.dependencies
