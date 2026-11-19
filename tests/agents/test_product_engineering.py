from __future__ import annotations

from pathlib import Path

import pytest

from erboard.agents.defaults import create_default_agent_registry
from erboard.agents.product_engineering import ProductEngineeringAgent
from erboard.agents.product_engineering.prompt import (
    PRODUCT_ENGINEERING_REVIEW_PROMPT,
)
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


def test_product_engineering_agent_identity():
    agent = ProductEngineeringAgent()

    assert agent.name == "product-engineering"
    assert agent.dependencies == ("repository-analyst",)


def test_product_engineering_agent_name():
    agent = ProductEngineeringAgent()
    assert agent.name == "product-engineering"


def test_product_engineering_agent_depends_on_repository_analyst():
    agent = ProductEngineeringAgent()
    assert agent.dependencies == ("repository-analyst",)


def test_product_engineering_agent_description():
    agent = ProductEngineeringAgent()
    assert len(agent.description) > 0
    assert "product" in agent.description.lower() or "domain" in agent.description.lower()
    assert agent.group == AgentGroup.PRODUCT_ENGINEERING
    assert "product-engineering" in agent.tags
    assert "product" in agent.tags
    assert "domain-logic" in agent.tags
    assert "workflows" in agent.tags


def test_product_engineering_agent_allows_only_product_engineering():
    agent = ProductEngineeringAgent()

    assert agent.allowed_categories == {
        FindingCategory.PRODUCT_ENGINEERING,
    }
    assert agent.allowed_finding_categories == frozenset(
        {FindingCategory.PRODUCT_ENGINEERING},
    )


def test_product_engineering_agent_is_registered():
    agents = build_agent_registry()

    matches = [agent for agent in agents if agent.name == "product-engineering"]

    assert len(matches) == 1


def test_product_engineering_prompt_covers_domain_behavior():
    prompt = PRODUCT_ENGINEERING_REVIEW_PROMPT

    assert "Business and domain rules" in prompt
    assert "Product workflows" in prompt
    assert "Edge cases" in prompt
    assert "Product state and lifecycle" in prompt
    assert "User-visible correctness" in prompt


def test_product_engineering_prompt_rejects_invented_requirements():
    prompt = PRODUCT_ENGINEERING_REVIEW_PROMPT

    assert "Do NOT invent business requirements" in prompt
    assert "Do NOT assume a hypothetical product requirement" in prompt


def test_product_engineering_prompt_requires_conflict_evidence():
    prompt = PRODUCT_ENGINEERING_REVIEW_PROMPT

    assert "When evidence conflicts" in prompt
    assert "identify the conflict" in prompt


def test_product_engineering_agent_evidence_policy():
    agent = ProductEngineeringAgent()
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
    assert SourceRole.SERVICE in policy.source_roles
    assert SourceRole.CONFIGURATION in policy.source_roles
    assert SourceRole.ENTRYPOINT in policy.source_roles


def test_product_engineering_agent_provider_agnostic():
    import erboard.agents.product_engineering.agent as pe_module

    source = Path(pe_module.__file__).read_text(encoding="utf-8")
    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_product_engineering_agent_run_produces_structured_findings(
    tmp_path: Path,
):
    (tmp_path / "orders.py").write_text(
        "class Order:\n"
        "    def cancel(self):\n"
        "        # Missing check for already completed order\n"
        "        self.status = 'cancelled'\n",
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
          "summary": "Order workflow allows invalid cancellation transition.",
          "findings": [
            {
              "category": "product_engineering",
              "severity": "high",
              "title": "Invalid order cancellation transition allowed",
              "description": "Order.cancel permits cancelling already completed orders.",
              "impact": "Users can cancel completed orders resulting in revenue loss.",
              "recommendation": "Enforce terminal state checks before cancelling.",
              "confidence": 0.95,
              "evidence_ids": ["ev-7c9d2f4a8b31e612"]
            }
          ]
        }
        """,
    )
    agent = ProductEngineeringAgent(llm=LLMService(provider))

    context = _create_context(tmp_path, state)
    result = agent.run(context)

    assert result.agent_name == "product-engineering"
    assert result.summary == "Order workflow allows invalid cancellation transition."
    assert len(result.findings) == 1
    assert result.findings[0].category == FindingCategory.PRODUCT_ENGINEERING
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
        FindingCategory.RELIABILITY,
        FindingCategory.PERFORMANCE,
        FindingCategory.ARCHITECTURE,
        FindingCategory.SECURITY,
        FindingCategory.TESTING,
        FindingCategory.OBSERVABILITY,
        FindingCategory.DEVOPS,
        FindingCategory.PRODUCTION_READINESS,
        FindingCategory.INFRASTRUCTURE_COST,
        FindingCategory.CACHING,
        FindingCategory.DOCUMENTATION,
        FindingCategory.DEVELOPER_EXPERIENCE,
    ],
)
def test_product_engineering_agent_rejects_disallowed_finding_categories(
    disallowed_category: FindingCategory,
):
    agent = ProductEngineeringAgent()
    validator = FindingValidator()

    invalid_result = AgentResult(
        agent_name="product-engineering",
        summary="Found non-product issue.",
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


def test_product_engineering_agent_registry_and_dependency_resolution():
    registry = create_default_agent_registry(MockLLMProvider())

    agent = registry.get("product-engineering")
    assert isinstance(agent, ProductEngineeringAgent)

    resolver = AgentDependencyResolver(registry.all())

    # Requesting only product-engineering resolves to repo_analyst and product-engineering
    plan = resolver.resolve(["product-engineering"])
    assert [a.name for a in plan] == ["repository-analyst", "product-engineering"]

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
