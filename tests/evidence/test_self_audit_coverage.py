from __future__ import annotations

from pathlib import Path

from erboard.agents.defaults import create_default_agent_registry
from erboard.evidence.budget import EvidenceProfile
from erboard.evidence.models import EvidenceType
from erboard.evidence.selector import EvidenceSelector
from erboard.llm.mock import MockLLMProvider
from erboard.repository.analyzer import RepositoryAnalyzer

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_self_audit_evidence_coverage_across_all_25_agents() -> None:
    intelligence = RepositoryAnalyzer(REPO_ROOT).analyze()
    registry = create_default_agent_registry(MockLLMProvider())
    agents = {agent.name: agent for agent in registry.all()}
    assert len(agents) == 25

    contexts = {
        name: EvidenceSelector(REPO_ROOT, policy=agent.evidence_policy, agent_name=name).select(
            intelligence
        )
        for name, agent in agents.items()
    }

    for name, agent in agents.items():
        ctx = contexts[name]
        assert ctx.total_items > 0, f"{name} selected 0 items"
        assert all(item.content for item in ctx.items), f"{name} has empty/None content"

        if agent.evidence_policy.resolved_profile() == EvidenceProfile.CODE:
            source_items = [item for item in ctx.items if item.evidence_type == EvidenceType.SOURCE]
            assert len(source_items) / ctx.total_items >= 0.50, (
                f"{name} got {len(source_items)}/{ctx.total_items} SOURCE items"
            )
            assert any(item.path.startswith("src/erboard/") for item in source_items), (
                f"{name} did not select any src/erboard/ file"
            )

    reliability_paths = {item.path for item in contexts["reliability"].items}
    assert reliability_paths & {
        "src/erboard/llm/retry.py",
        "src/erboard/review/checkpoint.py",
        "src/erboard/review/runner.py",
    }

    security_sources = [
        item.path
        for item in contexts["security"].items
        if item.evidence_type == EvidenceType.SOURCE and item.path.startswith("src/erboard/")
    ]
    assert len(security_sources) >= 1

    doc_paths = {item.path for item in contexts["documentation"].items}
    assert "HACKING.md" in doc_paths
    assert any(path.startswith("src/erboard/") for path in doc_paths)

    devops_paths = {item.path for item in contexts["devops"].items}
    dx_paths = {item.path for item in contexts["developer-experience"].items}
    assert devops_paths & {"install.sh", "install.ps1"}
    assert dx_paths & {"install.sh", "install.ps1"}
