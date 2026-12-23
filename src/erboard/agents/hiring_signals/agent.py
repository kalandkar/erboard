from __future__ import annotations

import logging
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from erboard.agents.hiring_signals.prompt import (
    SYSTEM_PROMPT,
    USER_INSTRUCTIONS,
)
from erboard.context.builder import ReviewContextBuilder
from erboard.core.agent import Agent, AgentContext, AgentResult
from erboard.core.agent_group import AgentGroup
from erboard.core.findings import Finding, FindingCategory
from erboard.evidence.budget import EvidenceProfile
from erboard.evidence.models import EvidenceCitation
from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.source_roles import SourceRole
from erboard.llm.models import LLMUsage
from erboard.llm.provider import LLMProvider
from erboard.llm.rate_pacer import AdaptiveRatePacer, get_global_rate_pacer
from erboard.llm.service import LLMService, resolve_llm_usage
from erboard.logging import get_logger, log_context, log_event
from erboard.progress import (
    AgentCompleted,
    AgentStarted,
    ContextDumpGenerated,
    ProgressReporter,
    ReviewPlanResolved,
    _format_token_count,
)
from erboard.reporting.html_dashboard import sanitize_project_name
from erboard.repository.context_dump import (
    DEFAULT_MAX_TOKENS_PER_CHUNK,
    RepoContextDump,
    generate_repo_context_dump,
)
from erboard.review.checkpoint import (
    HiringSignalsCheckpoint,
    delete_hiring_signals_checkpoint,
    get_hiring_signals_checkpoint_path,
    load_hiring_signals_checkpoint,
    record_hiring_signals_chunk_in_checkpoint,
)

_logger = get_logger(__name__)


def _resolve_provider_and_model(
    llm: Any,
    explicit_provider: str | None = None,
    explicit_model: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve provider and model names from explicit overrides or LLM instance."""
    target = getattr(llm, "provider", None) if llm is not None else None
    if target is None or isinstance(target, str):
        target = llm

    model_name = explicit_model
    if not model_name and llm is not None:
        model_name = getattr(llm, "model", None) or getattr(target, "model", None)
    if model_name is not None:
        model_name = str(model_name).strip() or None

    provider_name = explicit_provider
    if not provider_name and llm is not None:
        raw_prov = getattr(llm, "provider_name", None) or getattr(target, "provider_name", None)
        if isinstance(raw_prov, str) and raw_prov.strip():
            provider_name = raw_prov.strip()
        elif target is not None:
            cls_name = getattr(target, "__class__", type(target)).__name__
            if getattr(target, "vertexai", False):
                provider_name = "vertex-ai"
            elif cls_name.endswith("Provider") and len(cls_name) > len("Provider"):
                provider_name = cls_name.removesuffix("Provider").lower()
    if provider_name is not None:
        provider_name = str(provider_name).strip() or None

    return provider_name, model_name


def _is_mock_provider(provider: Any) -> bool:
    """Check if the given LLM provider is a test mock/fake."""
    if provider is None:
        return True
    cls_name = getattr(provider, "__class__", type(provider)).__name__
    if any(k in cls_name.lower() for k in ("mock", "fake", "recording")):
        return True
    inner = getattr(provider, "provider", None) or getattr(provider, "llm", None)
    if inner is not None:
        return _is_mock_provider(inner)
    return False


SIGNAL_STOP_WORDS: set[str] = {
    "rigorous",
    "comprehensive",
    "exceptional",
    "advanced",
    "robust",
    "proactive",
    "clean",
    "discipline",
    "verification",
    "verified",
    "handling",
    "pattern",
    "patterns",
    "practice",
    "practices",
    "system",
    "systems",
    "engine",
    "layer",
    "layered",
    "boundaries",
    "boundary",
    "isolation",
    "signal",
    "signals",
    "chunk",
    "chunks",
    "repo",
    "repository",
    "codebase",
    "project",
    "module",
    "modules",
    "file",
    "files",
    "item",
    "items",
    "of",
    "and",
    "in",
    "for",
    "with",
    "the",
    "a",
    "an",
    "at",
    "by",
    "from",
    "to",
    "on",
    "using",
    "via",
    "across",
    "over",
    "high",
    "deep",
    "strong",
    "solid",
    "thorough",
    "explicit",
    "consistent",
    "standard",
}


def _stem_signal_word(word: str) -> str:
    """Strip common morphological suffixes for robust token-stem similarity."""
    w = word.lower().strip()
    w = re.sub(r"[^\w]", "", w)
    for suffix in ("tion", "sion", "ment", "ing", "ies", "ed", "es", "s", "al"):
        if len(w) > len(suffix) + 3 and w.endswith(suffix):
            w = w[: -len(suffix)]
            break
    return w


def extract_signal_title_stems(title: str) -> set[str]:
    """Extract significant lowercase word stems from a signal title."""
    clean = re.sub(
        r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*",
        "",
        title,
        flags=re.IGNORECASE,
    )
    words = re.findall(r"[a-zA-Z0-9]+", clean.lower())
    stems: set[str] = set()
    for w in words:
        if len(w) <= 2 or w in SIGNAL_STOP_WORDS:
            continue
        stem = _stem_signal_word(w)
        if len(stem) >= 3 and stem not in SIGNAL_STOP_WORDS:
            stems.add(stem)
    return stems


def are_similar_signals(title_a: str, title_b: str) -> bool:
    """Check if two signal titles refer to the same underlying topic."""
    stems_a = extract_signal_title_stems(title_a)
    stems_b = extract_signal_title_stems(title_b)
    if not stems_a or not stems_b:
        return False
    overlap = len(stems_a & stems_b)
    min_len = min(len(stems_a), len(stems_b))
    return overlap >= 2 or (min_len == 1 and overlap == 1)


def _extract_finding_status(finding: Finding) -> str:
    """Extract evidence state category (demonstrated, potential, gap, unknown)."""
    m = re.match(r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]", finding.title, flags=re.IGNORECASE)
    if m:
        return m.group(1).lower()
    sev = str(getattr(finding, "severity", "")).lower()
    return "gap" if sev in ("low", "medium", "high", "critical") else "demonstrated"


def _extract_path_candidate_from_finding(finding: Finding) -> str | None:
    """Attempt to discover a referenced repository file path inside title/description."""
    combined = f"{finding.title} {finding.description or ''}"
    m = re.search(r"[`'\"]([a-zA-Z0-9_./-]+\.[a-zA-Z0-9_-]+)[`'\"]", combined)
    if m:
        cand = m.group(1).strip()
        if not cand.startswith("http") and "/" in cand:
            return cand
    return None


def coerce_finding_evidence_ids(
    finding: Finding,
    evidence_map: dict[str, str],
    allowed_evidence_ids: set[str],
    fallback_ev_id: str | None = None,
) -> Finding:
    """Strictly coerce all finding evidence IDs to verified registered item IDs."""
    existing_ids = list(getattr(finding, "evidence_ids", []))
    valid_ids: list[str] = [eid for eid in existing_ids if eid in allowed_evidence_ids]

    if not valid_ids:
        # Check if the model put file paths in evidence_ids instead of Evidence IDs
        for raw in existing_ids:
            if raw in evidence_map and evidence_map[raw] in allowed_evidence_ids:
                valid_ids.append(evidence_map[raw])
            else:
                for path_str, eid in evidence_map.items():
                    matches_path = path_str.endswith(raw) or raw.endswith(path_str)
                    if matches_path and eid in allowed_evidence_ids:
                        valid_ids.append(eid)
                        break

    if not valid_ids:
        cand_path = _extract_path_candidate_from_finding(finding)
        if cand_path:
            for path_str, eid in evidence_map.items():
                matches_cand = cand_path in path_str or path_str.endswith(cand_path)
                if matches_cand and eid in allowed_evidence_ids:
                    valid_ids.append(eid)
                    break

    if not valid_ids and fallback_ev_id and fallback_ev_id in allowed_evidence_ids:
        valid_ids.append(fallback_ev_id)

    unique_sorted = list(dict.fromkeys(valid_ids))
    return finding.model_copy(
        update={
            "evidence_ids": unique_sorted,
            "evidence_citations": [EvidenceCitation(evidence_id=eid) for eid in unique_sorted],
            "category": FindingCategory.HIRING_SIGNALS,
        }
    )


class HiringSignalAgent(Agent):
    """Review repository portfolio and hiring signals for engineering ability and credibility."""

    name = "hiring-signals"
    description = (
        "Evaluates portfolio presentation, hiring signals, engineering ability, "
        "technical depth, architecture decisions, reproducibility, and credibility "
        "to an external technical reviewer."
    )

    def __init__(
        self,
        llm: LLMProvider | LLMService | None = None,
        *,
        llm_service: LLMService | None = None,
        full_repo_chunked: bool = False,
        max_chunk_tokens: int = DEFAULT_MAX_TOKENS_PER_CHUNK,
        chunk_wait_seconds: float = 0.0,
        rate_pacer: AdaptiveRatePacer | None = None,
        provider: str | None = None,
        model: str | None = None,
    ) -> None:
        llm_obj = llm if llm is not None else llm_service
        self.llm = llm_obj
        self.llm_service = llm_obj
        self.full_repo_chunked = full_repo_chunked
        self.max_chunk_tokens = max_chunk_tokens
        self.chunk_wait_seconds = chunk_wait_seconds
        self.provider_name = provider
        self.model_name = model

        if rate_pacer is not None:
            self.rate_pacer = rate_pacer
        elif hasattr(llm_obj, "rate_pacer"):
            self.rate_pacer = llm_obj.rate_pacer
        else:
            self.rate_pacer = get_global_rate_pacer()

    @property
    def group(self) -> AgentGroup:
        return AgentGroup.HIRING_SIGNALS

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("repository-analyst",)

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(
            {
                "hiring-signals",
                "hiring",
                "portfolio",
                "technical-depth",
                "reproducibility",
                "credibility",
                "presentation",
            },
        )

    @property
    def allowed_finding_categories(
        self,
    ) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.HIRING_SIGNALS})

    @property
    def allowed_categories(self) -> frozenset[FindingCategory]:
        return self.allowed_finding_categories

    @property
    def evidence_policy(self) -> EvidencePolicy:
        return EvidencePolicy(
            include_dependencies=True,
            include_infrastructure=True,
            include_ci=True,
            include_documentation=True,
            include_tests=True,
            include_configuration=True,
            source_roles=[
                SourceRole.API,
                SourceRole.ENTRYPOINT,
                SourceRole.SERVICE,
                SourceRole.WORKER,
                SourceRole.DATA,
                SourceRole.CONFIGURATION,
                SourceRole.INFRASTRUCTURE,
                SourceRole.GENERIC,
            ],
            max_files=32,
            max_source_lines=250,
            source_context_lines=15,
            profile=EvidenceProfile.BASELINE,
            focus_terms=("main", "cli", "app", "server", "config", "settings", "router"),
        )

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        if self.full_repo_chunked:
            return self.run_chunked(context)

        review_state = context.review_state
        if review_state is None:
            raise ValueError(
                "Review state is required for portfolio and hiring signals review.",
            )

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError(
                "LLM provider must be configured for portfolio and hiring signals review.",
            )

        instructions = USER_INSTRUCTIONS
        if review_state.agent_results:
            prior_specialists = [
                (name, res)
                for name, res in review_state.agent_results.items()
                if name not in ("repository-analyst", self.name) and res.findings
            ]
            if prior_specialists:
                summary_lines = [
                    "\n\nPRIOR SPECIALIST OBSERVATIONS "
                    "(Reference for context; do not duplicate defect reports):"
                ]
                for name, res in prior_specialists:
                    summary_lines.append(f"\n- Specialist [{name}]:")
                    for f in res.findings[:5]:
                        summary_lines.append(f"  * [{f.severity}] {f.title}: {f.description}")
                instructions = f"{instructions}\n{''.join(summary_lines)}"

        context_builder = ReviewContextBuilder()
        review_context = context_builder.build(
            agent=self,
            repository_path=context.repository_path,
            instructions=instructions,
            intelligence=review_state.repository,
            review_state=review_state,
        )

        prompt = context_builder.format_for_llm(review_context)

        result = self.llm.generate_structured(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=prompt,
            response_model=AgentResult,
        )

        active_provider, active_model = _resolve_provider_and_model(
            self.llm, self.provider_name, self.model_name
        )
        findings = []
        for finding in result.findings:
            update_fields: dict[str, Any] = {}
            if finding.category not in self.allowed_finding_categories:
                update_fields["category"] = FindingCategory.HIRING_SIGNALS
            if active_provider and not getattr(finding, "providers", None):
                update_fields["providers"] = [active_provider]
            if active_model and not getattr(finding, "models", None):
                update_fields["models"] = [active_model]
            findings.append(finding.model_copy(update=update_fields) if update_fields else finding)

        data_meta: dict[str, object] = dict(getattr(result, "data", None) or {})
        if active_provider:
            data_meta.setdefault("providers", [active_provider])
        if active_model:
            data_meta.setdefault("models", [active_model])

        return result.model_copy(
            update={
                "agent_name": self.name,
                "findings": findings,
                "data": data_meta,
            },
        )

    def run_chunked(
        self,
        context: AgentContext,
        *,
        max_chunk_tokens: int | None = None,
        chunk_wait_seconds: float | None = None,
        resume: bool = True,
        progress: ProgressReporter | None = None,
        checkpoint_dir: Path | None = None,
    ) -> AgentResult:
        """Run sequential TPM-safe multi-chunk hiring signals review across the repository."""
        review_state = context.review_state
        if review_state is None:
            raise ValueError(
                "Review state is required for portfolio and hiring signals review.",
            )

        if self.llm is None and context.llm is not None:
            self.llm = context.llm
            self.llm_service = context.llm

        if self.llm is None:
            raise ValueError(
                "LLM provider must be configured for portfolio and hiring signals review.",
            )

        max_tokens = max_chunk_tokens or self.max_chunk_tokens
        repo_path = Path(context.repository_path).resolve()
        proj_name = sanitize_project_name(context.repository_name or repo_path.name)

        # 1. Generate repository context dump and chunks
        dump_start = time.monotonic()
        dump: RepoContextDump = generate_repo_context_dump(
            repo_path,
            max_tokens_per_chunk=max_tokens,
        )
        dump_duration = time.monotonic() - dump_start

        # 2. Register all evidence items into ReviewState catalog
        review_state.register_evidence_items(dump.evidence_items)
        all_evidence_ids = {item.evidence_id for item in dump.evidence_items}
        review_state.register_evidence(self.name, all_evidence_ids)

        if progress is not None:
            progress.on_event(
                ContextDumpGenerated(
                    filename=dump.output_path.name if dump.output_path else "context.md",
                    duration=dump_duration,
                    total_files=dump.total_files,
                    total_tokens=dump.total_tokens,
                    total_chunks=len(dump.chunks),
                    total_redactions=dump.total_redactions,
                    redacted_files_count=dump.redacted_files_count,
                )
            )
        elif dump.total_redactions > 0:
            sys.stderr.write(
                f"Secret scrubber redacted {dump.total_redactions} inline secret(s) "
                f"across {dump.redacted_files_count} file(s) before transmission\n"
            )
            sys.stderr.flush()

        if progress is not None:
            progress.on_event(
                ReviewPlanResolved(
                    total_agents=1,
                    plan_text=(
                        f"1 agent (hiring-signals across {len(dump.chunks)} TPM-safe chunks)"
                    ),
                )
            )

        detected_types: list[str] = []
        if review_state.repository and getattr(
            review_state.repository, "application_context", None
        ):
            app_ctx = review_state.repository.application_context
            if hasattr(app_ctx, "project_types") and app_ctx.project_types:
                detected_types = [
                    t.value if hasattr(t, "value") else str(t) for t in app_ctx.project_types
                ]

        is_mock = _is_mock_provider(self.llm) or "PYTEST_CURRENT_TEST" in os.environ

        active_provider, active_model = _resolve_provider_and_model(
            self.llm, self.provider_name, self.model_name
        )

        checkpoint: HiringSignalsCheckpoint | None = None
        if resume:
            checkpoint = load_hiring_signals_checkpoint(
                proj_name, repo_path, base_dir=checkpoint_dir
            )

        if checkpoint is None or checkpoint.total_chunks != len(dump.chunks):
            checkpoint = HiringSignalsCheckpoint(
                project_name=proj_name,
                repository_path=str(repo_path),
                provider=active_provider or "",
                model=active_model or "",
                total_chunks=len(dump.chunks),
                total_files=dump.total_files,
                total_tokens=dump.total_tokens,
            )

        all_findings: list[Finding] = []
        all_strengths: list[str] = []
        all_limitations: list[str] = []
        chunk_summaries: list[str] = []
        previous_signal_summaries: list[str] = []
        total_usage: LLMUsage | None = None
        restored_duration_seconds = 0.0
        live_duration_seconds = 0.0
        chunk_providers: list[str] = []
        chunk_models: list[str] = []
        chunk_executions: list[dict[str, Any]] = []

        total_chunks = len(dump.chunks)
        hs_chk_path = get_hiring_signals_checkpoint_path(proj_name, base_dir=checkpoint_dir)

        with log_context(agent=self.name, provider=active_provider, model=active_model):
            log_event(
                _logger,
                logging.INFO,
                "hiring_signals_chunk_plan",
                f"Prepared {total_chunks} hiring-signals chunk(s) "
                f"({dump.total_files} files, {dump.total_tokens} est. tokens)",
                data={
                    "total_chunks": total_chunks,
                    "total_files": dump.total_files,
                    "total_tokens": dump.total_tokens,
                    "resumed_chunks": sorted(checkpoint.completed_chunks.keys()),
                    "checkpoint_path": str(hs_chk_path),
                },
            )

            try:
                for chunk_idx, chunk in enumerate(dump.chunks, 1):
                    chunk_key = str(chunk_idx)
                    chunk_tokens_formatted = _format_token_count(chunk.estimated_tokens)
                    chunk_provider: str | None = None
                    chunk_model: str | None = None
                    chunk_duration = 0.0
                    chunk_usage: LLMUsage | None = None
                    was_resumed = False

                    # Check if this chunk was already completed in the checkpoint
                    if chunk_key in checkpoint.completed_chunks:
                        was_resumed = True
                        saved_entry = checkpoint.completed_chunks[chunk_key]
                        chunk_result = AgentResult.model_validate(saved_entry.result)
                        if saved_entry.usage:
                            chunk_result.usage = LLMUsage.model_validate(saved_entry.usage)
                        chunk_usage = chunk_result.usage
                        chunk_provider = saved_entry.provider or (checkpoint.provider or None)
                        chunk_model = saved_entry.model or (checkpoint.model or None)
                        chunk_duration = float(saved_entry.duration_seconds or 0.0)
                        restored_duration_seconds += chunk_duration

                        if progress is not None:
                            sig_cnt = len(chunk_result.findings)
                            lbl = f"{sig_cnt} signals (resumed)"
                            progress.on_event(
                                AgentCompleted(
                                    agent_name=f"hiring-signals (Chunk {chunk_idx}/{total_chunks})",
                                    index=chunk_idx,
                                    total=total_chunks,
                                    duration=saved_entry.duration_seconds,
                                    finding_count=sig_cnt,
                                    usage=chunk_result.usage,
                                    finding_label=lbl,
                                )
                            )
                    else:
                        # LLM call needed: dynamic adaptive sliding-window pacing
                        wait_sec = (
                            chunk_wait_seconds
                            if chunk_wait_seconds is not None
                            else self.chunk_wait_seconds
                        )
                        if wait_sec > 0 and not is_mock:
                            # Explicit manual override if specified
                            total_wait = int(math.ceil(wait_sec))
                            for rem in range(total_wait, 0, -1):
                                msg = (
                                    f"⏳ Waiting {rem}s before chunk {chunk_idx}/{total_chunks}..."
                                )
                                if progress is not None and hasattr(progress, "update_status"):
                                    progress.update_status(msg)
                                else:
                                    sys.stderr.write(f"\r{msg}")
                                    sys.stderr.flush()
                                time.sleep(1.0)
                            if progress is not None and hasattr(progress, "_stop_status"):
                                progress._stop_status()
                            else:
                                sys.stderr.write(" " * 110 + "\r")
                                sys.stderr.flush()
                        elif not is_mock:
                            # Zero-config adaptive rate pacing: 0s for Paid keys;
                            # exact needed wait for Free Tier
                            self.rate_pacer.wait_before_request(
                                estimated_input_tokens=chunk.estimated_tokens,
                                progress=progress,
                            )

                        log_event(
                            _logger,
                            logging.INFO,
                            "hiring_signals_chunk_start",
                            f"Starting hiring-signals chunk {chunk_idx}/{total_chunks}",
                            data={
                                "chunk_index": chunk_idx,
                                "total_chunks": total_chunks,
                                "estimated_tokens": chunk.estimated_tokens,
                                "files_count": len(chunk.file_paths),
                            },
                        )

                        if progress is not None:
                            progress.on_event(
                                AgentStarted(
                                    agent_name=(
                                        f"hiring-signals (Chunk {chunk_idx}/{total_chunks}, "
                                        f"{chunk_tokens_formatted} tokens)"
                                    ),
                                    index=chunk_idx,
                                    total=total_chunks,
                                )
                            )

                        chunk_start_monotonic = time.monotonic()

                        # Build chunk prompt
                        prompt_parts: list[str] = []
                        types_str = ", ".join(detected_types) or "general software engineering"
                        prompt_parts.append(
                            f"Repository: {context.repository_name}\n"
                            f"Detected Project Types: {types_str}\n"
                            f"Analyzing Context Chunk {chunk_idx} of {total_chunks} "
                            f"({chunk.estimated_tokens:,} tokens, "
                            f"{len(chunk.file_paths)} files in this part)\n"
                        )

                        evidence_mappings: list[str] = []
                        for path_str in chunk.file_paths:
                            ev_id = dump.evidence_map.get(path_str, "")
                            if ev_id:
                                evidence_mappings.append(f"Evidence ID: {ev_id} | Path: {path_str}")
                        if evidence_mappings:
                            prompt_parts.append(
                                "FILE EVIDENCE MAPPINGS (Reference these Evidence IDs in your "
                                "findings):\n" + "\n".join(evidence_mappings[:80]) + "\n"
                            )

                        if previous_signal_summaries:
                            compact_list = "\n".join(
                                f"- {s}" for s in previous_signal_summaries[-30:]
                            )
                            prompt_parts.append(
                                "PREVIOUSLY IDENTIFIED SIGNALS IN EARLIER CHUNKS:\n"
                                f"{compact_list}\n\n"
                                "INSTRUCTION: Do not repeat identical findings already listed "
                                "above unless\n"
                                "you are adding new concrete file evidence from this chunk; "
                                "focus on\n"
                                "uncovering new demonstrated strengths, potential signals, and "
                                "actionable\n"
                                "gaps in the files below.\n"
                            )

                        prompt_parts.append(
                            f"REPOSITORY CONTEXT (Part {chunk_idx}/{total_chunks}):\n"
                            f"{chunk.formatted_text}\n"
                        )
                        prompt_parts.append(f"\n{USER_INSTRUCTIONS}")

                        chunk_user_prompt = "\n\n".join(prompt_parts)

                        chunk_result = self.llm.generate_structured(
                            system_prompt=SYSTEM_PROMPT,
                            user_prompt=chunk_user_prompt,
                            response_model=AgentResult,
                        )

                        chunk_call_time = time.time()
                        chunk_duration = time.monotonic() - chunk_start_monotonic
                        live_duration_seconds += chunk_duration
                        chunk_provider = active_provider
                        chunk_model = active_model

                        chunk_usage = resolve_llm_usage(chunk_result, self.llm)
                        if chunk_usage is not None:
                            chunk_result.usage = chunk_usage

                        # Record request usage in adaptive rate pacer
                        actual_input_tokens = (
                            chunk_usage.input_tokens
                            if chunk_usage and getattr(chunk_usage, "input_tokens", None)
                            else chunk.estimated_tokens
                        )
                        self.rate_pacer.record_request(
                            call_start_time=chunk_start_monotonic,
                            call_end_time=time.monotonic(),
                            actual_input_tokens=actual_input_tokens,
                        )

                        # Save checkpoint immediately
                        record_hiring_signals_chunk_in_checkpoint(
                            checkpoint=checkpoint,
                            chunk_index=chunk_idx,
                            result=chunk_result,
                            duration_seconds=chunk_duration,
                            usage=chunk_usage,
                            call_timestamp=chunk_call_time,
                            base_dir=checkpoint_dir,
                            provider=chunk_provider,
                            model=chunk_model,
                        )
                        log_event(
                            _logger,
                            logging.INFO,
                            "checkpoint_saved",
                            f"Saved hiring-signals checkpoint after chunk "
                            f"{chunk_idx}/{total_chunks}",
                            data={
                                "checkpoint_path": str(hs_chk_path),
                                "chunk_index": chunk_idx,
                                "completed_chunks": len(checkpoint.completed_chunks),
                            },
                        )

                        if progress is not None:
                            sig_cnt = len(chunk_result.findings)
                            lbl = "1 signal" if sig_cnt == 1 else f"{sig_cnt} signals"
                            progress.on_event(
                                AgentCompleted(
                                    agent_name=f"hiring-signals (Chunk {chunk_idx}/{total_chunks})",
                                    index=chunk_idx,
                                    total=total_chunks,
                                    duration=chunk_duration,
                                    finding_count=sig_cnt,
                                    usage=chunk_usage,
                                    finding_label=lbl,
                                )
                            )

                    if chunk_provider and chunk_provider not in chunk_providers:
                        chunk_providers.append(chunk_provider)
                    if chunk_model and chunk_model not in chunk_models:
                        chunk_models.append(chunk_model)

                    # Accumulate chunk outputs
                    if chunk_usage is not None:
                        total_usage = (
                            (total_usage + chunk_usage)
                            if total_usage is not None
                            else chunk_usage.model_copy()
                        )

                    if chunk_result.summary:
                        chunk_summaries.append(chunk_result.summary)
                    if chunk_result.strengths:
                        all_strengths.extend(chunk_result.strengths)
                    if chunk_result.limitations:
                        all_limitations.extend(chunk_result.limitations)

                    fallback_ev = (
                        chunk.evidence_ids[0]
                        if chunk.evidence_ids
                        else (dump.evidence_items[0].evidence_id if dump.evidence_items else None)
                    )

                    chunk_dedup_count = 0
                    chunk_added_count = 0
                    for finding in chunk_result.findings:
                        coerced = coerce_finding_evidence_ids(
                            finding=finding,
                            evidence_map=dump.evidence_map,
                            allowed_evidence_ids=all_evidence_ids,
                            fallback_ev_id=fallback_ev,
                        )
                        finding_providers = list(getattr(coerced, "providers", []) or [])
                        if chunk_provider and chunk_provider not in finding_providers:
                            finding_providers.append(chunk_provider)
                        finding_models = list(getattr(coerced, "models", []) or [])
                        if chunk_model and chunk_model not in finding_models:
                            finding_models.append(chunk_model)
                        if finding_providers or finding_models:
                            coerced = coerced.model_copy(
                                update={
                                    "providers": finding_providers,
                                    "models": finding_models,
                                }
                            )

                        coerced_status = _extract_finding_status(coerced)
                        clean_title = re.sub(
                            r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]\s*",
                            "",
                            coerced.title,
                            flags=re.IGNORECASE,
                        ).strip()

                        # Find any existing finding in all_findings with same status & similar title
                        matched_idx: int | None = None
                        for idx, existing_f in enumerate(all_findings):
                            existing_status = _extract_finding_status(existing_f)
                            if existing_status == coerced_status and are_similar_signals(
                                existing_f.title, coerced.title
                            ):
                                matched_idx = idx
                                break

                        if matched_idx is not None:
                            chunk_dedup_count += 1
                            existing = all_findings[matched_idx]
                            combined_ids = list(
                                dict.fromkeys(existing.evidence_ids + coerced.evidence_ids)
                            )[:6]
                            max_conf = max(
                                float(getattr(existing, "confidence", 1.0)),
                                float(getattr(coerced, "confidence", 1.0)),
                            )
                            rich_desc = (
                                coerced.description
                                if len(coerced.description or "") > len(existing.description or "")
                                else existing.description
                            )
                            rich_impact = (
                                coerced.impact
                                if len(coerced.impact or "") > len(existing.impact or "")
                                else existing.impact
                            )
                            rich_rec = (
                                coerced.recommendation
                                if len(getattr(coerced, "recommendation", "") or "")
                                > len(getattr(existing, "recommendation", "") or "")
                                else getattr(existing, "recommendation", None)
                            )
                            merged_providers = list(
                                dict.fromkeys(
                                    list(getattr(existing, "providers", []) or [])
                                    + list(getattr(coerced, "providers", []) or [])
                                )
                            )
                            merged_models = list(
                                dict.fromkeys(
                                    list(getattr(existing, "models", []) or [])
                                    + list(getattr(coerced, "models", []) or [])
                                )
                            )

                            all_findings[matched_idx] = existing.model_copy(
                                update={
                                    "evidence_ids": combined_ids,
                                    "evidence_citations": [
                                        EvidenceCitation(evidence_id=eid) for eid in combined_ids
                                    ],
                                    "confidence": max_conf,
                                    "description": rich_desc,
                                    "impact": rich_impact,
                                    "recommendation": rich_rec,
                                    "providers": merged_providers,
                                    "models": merged_models,
                                }
                            )
                        else:
                            chunk_added_count += 1
                            all_findings.append(coerced)

                            status_match = re.match(
                                r"^\[(DEMONSTRATED|POTENTIAL|GAP|UNKNOWN)\]",
                                coerced.title,
                                flags=re.IGNORECASE,
                            )
                            status_label = (
                                status_match.group(1).upper() if status_match else "SIGNAL"
                            )
                            previous_signal_summaries.append(f"[{status_label}] {clean_title}")

                    chunk_executions.append(
                        {
                            "chunk_index": chunk_idx,
                            "total_chunks": total_chunks,
                            "files_count": len(chunk.file_paths),
                            "estimated_tokens": chunk.estimated_tokens,
                            "duration_seconds": round(float(chunk_duration), 3),
                            "input_tokens": int(chunk_usage.input_tokens or 0)
                            if chunk_usage
                            else 0,
                            "output_tokens": int(chunk_usage.output_tokens or 0)
                            if chunk_usage
                            else 0,
                            "total_tokens": int(chunk_usage.total_tokens or 0)
                            if chunk_usage
                            else 0,
                            "raw_signals_count": len(chunk_result.findings),
                            "added_signals_count": chunk_added_count,
                            "deduplicated_signals_count": chunk_dedup_count,
                            "resumed": was_resumed,
                            "provider": chunk_provider or active_provider,
                            "model": chunk_model or active_model,
                        }
                    )

                    log_event(
                        _logger,
                        logging.INFO,
                        "hiring_signals_chunk_resumed"
                        if was_resumed
                        else "hiring_signals_chunk_complete",
                        f"Chunk {chunk_idx}/{total_chunks} processed "
                        f"({chunk_added_count} added, {chunk_dedup_count} deduplicated)",
                        data={
                            "chunk_index": chunk_idx,
                            "total_chunks": total_chunks,
                            "resumed": was_resumed,
                            "duration_seconds": round(float(chunk_duration), 3),
                            "raw_signals_count": len(chunk_result.findings),
                            "deduplicated_count": chunk_dedup_count,
                            "added_count": chunk_added_count,
                            "input_tokens": chunk_usage.input_tokens if chunk_usage else None,
                            "output_tokens": chunk_usage.output_tokens if chunk_usage else None,
                            "total_tokens": chunk_usage.total_tokens if chunk_usage else None,
                        },
                        provider=chunk_provider or active_provider,
                        model=chunk_model or active_model,
                    )
            except KeyboardInterrupt:
                log_event(
                    _logger,
                    logging.WARNING,
                    "hiring_signals_cancelled",
                    "Hiring signals chunked review cancelled via KeyboardInterrupt (SIGINT)",
                    data={
                        "completed_chunks": len(checkpoint.completed_chunks),
                        "total_chunks": total_chunks,
                    },
                )
                raise

        # All chunks completed successfully! Delete checkpoint
        delete_hiring_signals_checkpoint(proj_name, base_dir=checkpoint_dir)

        if len(chunk_summaries) == 1:
            final_summary = chunk_summaries[0]
        elif chunk_summaries:
            final_summary = "\n\n".join(chunk_summaries)
        else:
            final_summary = "Completed portfolio and hiring signals review across the repository."

        merged_result = AgentResult(
            agent_name=self.name,
            summary=final_summary,
            findings=all_findings,
            strengths=list(dict.fromkeys(all_strengths)),
            limitations=list(dict.fromkeys(all_limitations)),
            usage=total_usage,
            data={
                "chunks_analyzed": total_chunks,
                "context_tokens": dump.total_tokens,
                "total_files_analyzed": dump.total_files,
                "context_dump_path": str(dump.output_path) if dump.output_path else None,
                "providers": chunk_providers,
                "models": chunk_models,
                "restored_duration_seconds": restored_duration_seconds,
                "chunk_duration_seconds": restored_duration_seconds + live_duration_seconds,
                "chunk_executions": chunk_executions,
            },
        )

        return merged_result
