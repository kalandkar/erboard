from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from erboard.core.agent import AgentResult
from erboard.evidence.models import EvidenceItem
from erboard.llm.models import LLMUsage
from erboard.logging import get_logger, log_event
from erboard.reporting.html_dashboard import get_project_reports_dir
from erboard.review.state import ReviewState

_logger = get_logger(__name__)


def _repository_paths_match(
    target_path: str | Path,
    checkpoint_path: str | Path,
) -> bool:
    """Return True only when both paths resolve to the exact same normalized location."""
    target_norm = os.path.normcase(str(Path(target_path).resolve()))
    checkpoint_norm = os.path.normcase(str(Path(checkpoint_path).resolve()))
    return target_norm == checkpoint_norm


class AgentCheckpointEntry(BaseModel):
    """Serialized checkpoint entry for a completed specialist agent."""

    agent_name: str
    result: dict[str, Any]
    duration_seconds: float = 0.0
    usage: dict[str, Any] | None = None
    supplied_evidence_ids: list[str] = Field(default_factory=list)
    provider: str | None = None
    model: str | None = None


class ReviewCheckpoint(BaseModel):
    """Incremental progress checkpoint for a review session."""

    project_name: str
    repository_path: str
    git_commit: str | None = None
    agent_plan: list[str] = Field(default_factory=list)
    provider: str = ""
    model: str = ""
    updated_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat(),
    )
    completed_agents: dict[str, AgentCheckpointEntry] = Field(default_factory=dict)
    evidence_catalog: dict[str, dict[str, Any]] = Field(default_factory=dict)


def get_checkpoint_path(
    project_name: str,
    base_dir: Path | None = None,
) -> Path:
    """Return the absolute path to the project's checkpoint.json file."""
    return get_project_reports_dir(project_name, base_dir=base_dir) / "checkpoint.json"


def load_checkpoint(
    project_name: str,
    repository_path: str | Path,
    base_dir: Path | None = None,
) -> ReviewCheckpoint | None:
    """Load and validate an existing checkpoint if it matches the target repository."""
    path = get_checkpoint_path(project_name, base_dir=base_dir)
    if not path.is_file():
        return None

    try:
        raw_data = json.loads(path.read_text(encoding="utf-8"))
        checkpoint = ReviewCheckpoint.model_validate(raw_data)

        # Verify repository path matches exactly after resolution
        if not _repository_paths_match(repository_path, checkpoint.repository_path):
            return None

        return checkpoint
    except Exception:
        return None


def save_checkpoint(
    checkpoint: ReviewCheckpoint,
    base_dir: Path | None = None,
) -> Path | None:
    """Save the checkpoint to disk, gracefully handling read-only environments."""
    checkpoint.updated_at = datetime.now(UTC).isoformat()
    path = get_checkpoint_path(checkpoint.project_name, base_dir=base_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(".tmp")
        temp_path.write_text(
            checkpoint.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(path)
        return path
    except (OSError, PermissionError):
        return None


def delete_checkpoint(
    project_name: str,
    base_dir: Path | None = None,
) -> bool:
    """Delete the checkpoint file if present."""
    path = get_checkpoint_path(project_name, base_dir=base_dir)
    try:
        if path.is_file():
            path.unlink()
            return True
        return False
    except (OSError, PermissionError):
        return False


def record_agent_in_checkpoint(
    checkpoint: ReviewCheckpoint,
    agent_name: str,
    result: AgentResult,
    duration_seconds: float,
    usage: LLMUsage | None,
    supplied_evidence_ids: set[str],
    evidence_items: list[EvidenceItem] | None = None,
    base_dir: Path | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> None:
    """Record an agent completion in the checkpoint and persist to disk."""
    # Register any evidence items in the catalog
    if evidence_items:
        for item in evidence_items:
            checkpoint.evidence_catalog[item.evidence_id] = item.model_dump(mode="json")

    resolved_provider = provider if provider is not None else (checkpoint.provider or None)
    resolved_model = model if model is not None else (checkpoint.model or None)

    entry = AgentCheckpointEntry(
        agent_name=agent_name,
        result=result.model_dump(mode="json"),
        duration_seconds=duration_seconds,
        usage=usage.model_dump(mode="json") if usage else None,
        supplied_evidence_ids=sorted(supplied_evidence_ids),
        provider=resolved_provider,
        model=resolved_model,
    )
    checkpoint.completed_agents[agent_name] = entry
    save_checkpoint(checkpoint, base_dir=base_dir)


def hydrate_state_from_checkpoint(
    state: ReviewState,
    checkpoint: ReviewCheckpoint,
) -> list[str]:
    """Hydrate a ReviewState with evidence and results from a checkpoint.

    Returns the list of restored agent names in order of execution.
    """
    # 1. Restore evidence catalog
    for eid, item_dict in checkpoint.evidence_catalog.items():
        try:
            item = EvidenceItem.model_validate(item_dict)
            state.evidence_catalog[eid] = item
        except Exception:
            log_event(
                _logger,
                logging.WARNING,
                "checkpoint_evidence_invalid",
                f"Skipped invalid checkpoint evidence item '{eid}' during hydration",
                data={"evidence_id": eid, "project_name": checkpoint.project_name},
                exc_info=True,
            )

    restored_agents: list[str] = []
    provenance_map: dict[str, dict[str, Any]] = {}

    # 2. Restore agent evidence IDs and agent results (validate before mutating state)
    for agent_name, entry in checkpoint.completed_agents.items():
        try:
            result = AgentResult.model_validate(entry.result)
            if entry.usage:
                result.usage = LLMUsage.model_validate(entry.usage)
        except Exception:
            log_event(
                _logger,
                logging.WARNING,
                "checkpoint_agent_invalid",
                f"Skipped invalid checkpoint entry for agent '{agent_name}' during hydration",
                data={"agent_name": agent_name, "project_name": checkpoint.project_name},
                exc_info=True,
            )
            continue

        state.register_evidence(agent_name, entry.supplied_evidence_ids)
        state.add_result(result)
        restored_agents.append(agent_name)
        provenance_map[agent_name] = {
            "provider": entry.provider or (checkpoint.provider or None),
            "model": entry.model or (checkpoint.model or None),
            "duration_seconds": entry.duration_seconds,
        }

    if provenance_map:
        state.metadata["checkpoint_agent_provenance"] = provenance_map

    return restored_agents


class HiringSignalsChunkEntry(BaseModel):
    """Serialized checkpoint entry for a completed repository context chunk."""

    chunk_index: int
    result: dict[str, Any]
    duration_seconds: float = 0.0
    usage: dict[str, Any] | None = None
    timestamp: float = 0.0
    provider: str | None = None
    model: str | None = None


class HiringSignalsCheckpoint(BaseModel):
    """Incremental progress checkpoint for a hiring-signals chunked review session."""

    project_name: str
    repository_path: str
    provider: str = ""
    model: str = ""
    total_chunks: int = 0
    total_files: int = 0
    total_tokens: int = 0
    last_llm_call_timestamp: float = 0.0
    updated_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat(),
    )
    completed_chunks: dict[str, HiringSignalsChunkEntry] = Field(default_factory=dict)


def get_hiring_signals_checkpoint_path(
    project_name: str,
    base_dir: Path | None = None,
) -> Path:
    """Return the absolute path to the project's hiring_signals_checkpoint.json file."""
    reports_dir = get_project_reports_dir(project_name, base_dir=base_dir)
    return reports_dir / "hiring_signals_checkpoint.json"


def load_hiring_signals_checkpoint(
    project_name: str,
    repository_path: str | Path,
    base_dir: Path | None = None,
) -> HiringSignalsCheckpoint | None:
    """Load and validate an existing hiring signals checkpoint if it matches the repository."""
    path = get_hiring_signals_checkpoint_path(project_name, base_dir=base_dir)
    if not path.is_file():
        return None

    try:
        raw_data = json.loads(path.read_text(encoding="utf-8"))
        checkpoint = HiringSignalsCheckpoint.model_validate(raw_data)

        if not _repository_paths_match(repository_path, checkpoint.repository_path):
            return None

        return checkpoint
    except Exception:
        return None


def save_hiring_signals_checkpoint(
    checkpoint: HiringSignalsCheckpoint,
    base_dir: Path | None = None,
) -> Path | None:
    """Save hiring signals checkpoint to disk, gracefully handling read-only environments."""
    checkpoint.updated_at = datetime.now(UTC).isoformat()
    path = get_hiring_signals_checkpoint_path(checkpoint.project_name, base_dir=base_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(".tmp")
        temp_path.write_text(
            checkpoint.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(path)
        return path
    except (OSError, PermissionError):
        return None


def delete_hiring_signals_checkpoint(
    project_name: str,
    base_dir: Path | None = None,
) -> bool:
    """Delete the hiring signals checkpoint file if present."""
    path = get_hiring_signals_checkpoint_path(project_name, base_dir=base_dir)
    try:
        if path.is_file():
            path.unlink()
            return True
        return False
    except (OSError, PermissionError):
        return False


def record_hiring_signals_chunk_in_checkpoint(
    checkpoint: HiringSignalsCheckpoint,
    chunk_index: int,
    result: AgentResult,
    duration_seconds: float,
    usage: LLMUsage | None,
    call_timestamp: float,
    base_dir: Path | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> None:
    """Record a chunk analysis completion in the hiring signals checkpoint and persist."""
    resolved_provider = provider if provider is not None else (checkpoint.provider or None)
    resolved_model = model if model is not None else (checkpoint.model or None)
    entry = HiringSignalsChunkEntry(
        chunk_index=chunk_index,
        result=result.model_dump(mode="json"),
        duration_seconds=duration_seconds,
        usage=usage.model_dump(mode="json") if usage else None,
        timestamp=call_timestamp,
        provider=resolved_provider,
        model=resolved_model,
    )
    checkpoint.completed_chunks[str(chunk_index)] = entry
    checkpoint.last_llm_call_timestamp = call_timestamp
    save_hiring_signals_checkpoint(checkpoint, base_dir=base_dir)
