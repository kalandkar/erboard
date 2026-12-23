from __future__ import annotations

from pathlib import Path

from erboard.core.agent import AgentResult
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.evidence.models import EvidenceItem, EvidenceType
from erboard.llm.models import LLMUsage
from erboard.review.checkpoint import (
    AgentCheckpointEntry,
    HiringSignalsCheckpoint,
    ReviewCheckpoint,
    delete_checkpoint,
    get_checkpoint_path,
    hydrate_state_from_checkpoint,
    load_checkpoint,
    load_hiring_signals_checkpoint,
    record_agent_in_checkpoint,
    save_checkpoint,
    save_hiring_signals_checkpoint,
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


def test_hydrate_state_validates_before_registering_evidence(
    tmp_path: Path,
    caplog: object,
) -> None:
    """Verify corrupt result or usage leaves zero evidence registered for the failed agent."""
    import logging

    import pytest

    assert isinstance(caplog, pytest.LogCaptureFixture)

    ev_good = _make_evidence_item("ev-1111111111111111")
    ev_bad_res = _make_evidence_item("ev-2222222222222222")
    ev_bad_usage = _make_evidence_item("ev-3333333333333333")
    good_result = _make_agent_result("architecture", ev_good.evidence_id)
    bad_usage_result = _make_agent_result("reliability", ev_bad_usage.evidence_id)

    chk = ReviewCheckpoint(
        project_name="atomic-hydrate",
        repository_path=str(tmp_path / "atomic-hydrate"),
        evidence_catalog={
            ev_good.evidence_id: ev_good.model_dump(mode="json"),
            ev_bad_res.evidence_id: ev_bad_res.model_dump(mode="json"),
            ev_bad_usage.evidence_id: ev_bad_usage.model_dump(mode="json"),
        },
        completed_agents={
            "architecture": AgentCheckpointEntry(
                agent_name="architecture",
                result=good_result.model_dump(mode="json"),
                usage=good_result.usage.model_dump(mode="json") if good_result.usage else None,
                supplied_evidence_ids=[ev_good.evidence_id],
            ),
            "security": AgentCheckpointEntry(
                agent_name="security",
                result={"findings": "not-a-list"},
                supplied_evidence_ids=[ev_bad_res.evidence_id],
            ),
            "reliability": AgentCheckpointEntry(
                agent_name="reliability",
                result=bad_usage_result.model_dump(mode="json"),
                usage={"input_tokens": "not-an-int"},
                supplied_evidence_ids=[ev_bad_usage.evidence_id],
            ),
        },
    )

    state = ReviewState()
    with caplog.at_level(logging.WARNING):
        restored = hydrate_state_from_checkpoint(state, chk)

    assert restored == ["architecture"]
    assert state.evidence_ids_for("architecture") == {ev_good.evidence_id}
    assert state.evidence_ids_for("security") == set()
    assert state.evidence_ids_for("reliability") == set()
    assert "security" not in state.agent_results
    assert "reliability" not in state.agent_results
    assert (
        len(
            [
                r
                for r in caplog.records
                if getattr(r, "erb_event", None) == "checkpoint_agent_invalid"
            ]
        )
        == 2
    )


def test_load_checkpoints_reject_same_basename_different_paths(tmp_path: Path) -> None:
    """Verify two distinct checkouts sharing basename 'erboard' never cross-hydrate."""
    repo_a = tmp_path / "dir_a" / "erboard"
    repo_b = tmp_path / "dir_b" / "erboard"
    repo_a.mkdir(parents=True)
    repo_b.mkdir(parents=True)
    base_dir = tmp_path / "reports"

    review_chk = ReviewCheckpoint(project_name="erboard", repository_path=str(repo_a))
    save_checkpoint(review_chk, base_dir=base_dir)

    hs_chk = HiringSignalsCheckpoint(project_name="erboard", repository_path=str(repo_a))
    save_hiring_signals_checkpoint(hs_chk, base_dir=base_dir)

    # Exact resolved path (including non-normalized equivalent) loads cleanly
    non_normalized_a = repo_a / ".." / "erboard"
    assert load_checkpoint("erboard", repo_a, base_dir=base_dir) is not None
    assert load_checkpoint("erboard", non_normalized_a, base_dir=base_dir) is not None
    assert load_hiring_signals_checkpoint("erboard", repo_a, base_dir=base_dir) is not None
    assert (
        load_hiring_signals_checkpoint("erboard", non_normalized_a, base_dir=base_dir) is not None
    )

    # Different directory with identical basename 'erboard' must return None
    assert load_checkpoint("erboard", repo_b, base_dir=base_dir) is None
    assert load_hiring_signals_checkpoint("erboard", repo_b, base_dir=base_dir) is None
