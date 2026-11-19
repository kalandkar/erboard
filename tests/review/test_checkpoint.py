from __future__ import annotations

from pathlib import Path

from erboard.core.agent import AgentResult
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.evidence.models import EvidenceItem, EvidenceType
from erboard.llm.models import LLMUsage
from erboard.review.checkpoint import (
    ReviewCheckpoint,
    delete_checkpoint,
    get_checkpoint_path,
    hydrate_state_from_checkpoint,
    load_checkpoint,
    record_agent_in_checkpoint,
    save_checkpoint,
)
from erboard.review.state import ReviewState


def _make_evidence_item(eid: str = "ev-1111222233334444") -> EvidenceItem:
    return EvidenceItem(
        evidence_id=eid,
        evidence_type=EvidenceType.SOURCE,
        path="src/main.py",
        content="print('hello')",
        relevance=1.0,
        reason="Main entry",
    )


def _make_agent_result(agent_name: str, eid: str) -> AgentResult:
    finding = Finding(
        category=FindingCategory.ARCHITECTURE,
        severity=FindingSeverity.HIGH,
        title=f"{agent_name} finding",
        description="Desc",
        impact="Impact",
        recommendation="Rec",
        confidence=0.9,
        evidence_ids=[eid],
    )
    return AgentResult(
        agent_name=agent_name,
        summary=f"{agent_name} summary",
        findings=[finding],
        usage=LLMUsage(input_tokens=100, output_tokens=50, total_tokens=150),
    )


def test_checkpoint_save_and_load(tmp_path: Path) -> None:
    repo_dir = tmp_path / "my-repo"
    repo_dir.mkdir()

    chk = ReviewCheckpoint(
        project_name="my-repo",
        repository_path=str(repo_dir),
        agent_plan=["architecture", "security"],
        provider="gemini",
        model="gemini-3.5-flash-lite",
    )

    path = save_checkpoint(chk, base_dir=tmp_path)
    assert path is not None
    assert path.is_file()
    assert path == get_checkpoint_path("my-repo", base_dir=tmp_path)

    # Valid load
    loaded = load_checkpoint("my-repo", repo_dir, base_dir=tmp_path)
    assert loaded is not None
    assert loaded.project_name == "my-repo"
    assert loaded.agent_plan == ["architecture", "security"]

    # Mismatched repository path
    mismatched = load_checkpoint("my-repo", tmp_path / "other-repo", base_dir=tmp_path)
    assert mismatched is None


def test_record_agent_and_hydrate_state(tmp_path: Path) -> None:
    repo_dir = tmp_path / "sample-app"
    repo_dir.mkdir()

    chk = ReviewCheckpoint(
        project_name="sample-app",
        repository_path=str(repo_dir),
        agent_plan=["architecture", "reliability"],
    )

    ev_item = _make_evidence_item("ev-aaaaaaaaaaaaaaaa")
    res = _make_agent_result("architecture", ev_item.evidence_id)

    record_agent_in_checkpoint(
        chk,
        agent_name="architecture",
        result=res,
        duration_seconds=3.5,
        usage=res.usage,
        supplied_evidence_ids={ev_item.evidence_id},
        evidence_items=[ev_item],
        base_dir=tmp_path,
    )

    # Check persistence
    loaded = load_checkpoint("sample-app", repo_dir, base_dir=tmp_path)
    assert loaded is not None
    assert "architecture" in loaded.completed_agents
    assert loaded.completed_agents["architecture"].duration_seconds == 3.5
    assert ev_item.evidence_id in loaded.evidence_catalog

    # Hydrate state
    state = ReviewState()
    restored = hydrate_state_from_checkpoint(state, loaded)
    assert restored == ["architecture"]
    assert "architecture" in state.agent_results
    assert state.get_evidence_item(ev_item.evidence_id) is not None
    assert state.evidence_ids_for("architecture") == {ev_item.evidence_id}


def test_delete_checkpoint(tmp_path: Path) -> None:
    chk = ReviewCheckpoint(
        project_name="del-proj",
        repository_path=str(tmp_path),
    )
    save_checkpoint(chk, base_dir=tmp_path)
    assert get_checkpoint_path("del-proj", base_dir=tmp_path).is_file()

    assert delete_checkpoint("del-proj", base_dir=tmp_path) is True
    assert not get_checkpoint_path("del-proj", base_dir=tmp_path).is_file()
    assert delete_checkpoint("del-proj", base_dir=tmp_path) is False
