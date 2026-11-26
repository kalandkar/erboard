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


def test_checkpoint_persists_per_agent_provider_model_and_hydrates_legacy(tmp_path: Path) -> None:
    import json

    repo_dir = tmp_path / "provenance-app"
    repo_dir.mkdir()

    chk = ReviewCheckpoint(
        project_name="provenance-app",
        repository_path=str(repo_dir),
        agent_plan=["architecture", "security"],
        provider="gemini",
        model="gemini-4-hydrogen",
    )

    ev_item = _make_evidence_item("ev-bbbbbbbbbbbbbbbb")
    arch_res = _make_agent_result("architecture", ev_item.evidence_id)
    record_agent_in_checkpoint(
        chk,
        agent_name="architecture",
        result=arch_res,
        duration_seconds=12.4,
        usage=arch_res.usage,
        supplied_evidence_ids={ev_item.evidence_id},
        evidence_items=[ev_item],
        base_dir=tmp_path,
        provider="gemini",
        model="gemini-4-hydrogen",
    )

    sec_res = _make_agent_result("security", ev_item.evidence_id)
    record_agent_in_checkpoint(
        chk,
        agent_name="security",
        result=sec_res,
        duration_seconds=4.9,
        usage=sec_res.usage,
        supplied_evidence_ids={ev_item.evidence_id},
        evidence_items=[ev_item],
        base_dir=tmp_path,
        provider="openrouter",
        model="meta-llama/llama-3.3-70b-instruct:free",
    )

    loaded = load_checkpoint("provenance-app", repo_dir, base_dir=tmp_path)
    assert loaded is not None
    assert loaded.completed_agents["architecture"].provider == "gemini"
    assert loaded.completed_agents["architecture"].model == "gemini-4-hydrogen"
    assert loaded.completed_agents["security"].provider == "openrouter"
    assert loaded.completed_agents["security"].model == "meta-llama/llama-3.3-70b-instruct:free"

    state = ReviewState()
    hydrate_state_from_checkpoint(state, loaded)
    prov_meta = state.metadata["checkpoint_agent_provenance"]
    assert prov_meta["architecture"]["provider"] == "gemini"
    assert prov_meta["architecture"]["model"] == "gemini-4-hydrogen"
    assert prov_meta["security"]["provider"] == "openrouter"
    assert prov_meta["security"]["model"] == "meta-llama/llama-3.3-70b-instruct:free"

    # Legacy checkpoint without per-agent provider/model falls back to top-level checkpoint fields
    chk_path = get_checkpoint_path("provenance-app", base_dir=tmp_path)
    raw = json.loads(chk_path.read_text(encoding="utf-8"))
    raw["completed_agents"]["architecture"].pop("provider", None)
    raw["completed_agents"]["architecture"].pop("model", None)
    chk_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    legacy_loaded = load_checkpoint("provenance-app", repo_dir, base_dir=tmp_path)
    assert legacy_loaded is not None
    legacy_state = ReviewState()
    hydrate_state_from_checkpoint(legacy_state, legacy_loaded)
    legacy_prov = legacy_state.metadata["checkpoint_agent_provenance"]
    assert legacy_prov["architecture"]["provider"] == "gemini"
    assert legacy_prov["architecture"]["model"] == "gemini-4-hydrogen"
