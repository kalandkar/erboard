from __future__ import annotations

from pathlib import Path

import pytest

from erboard.core.agent import AgentResult
from erboard.core.findings import Finding, FindingCategory, FindingSeverity

if not hasattr(FindingCategory, "API_DESIGN"):
    FindingCategory.API_DESIGN = FindingCategory.API  # type: ignore[attr-defined]
from erboard.llm.mock import MockLLMProvider
from erboard.synthesis import (
    ReviewSynthesis,
    ReviewSynthesisAgent,
    ReviewTheme,
    SourceFinding,
    SynthesisValidationError,
    SynthesisValidator,
    SynthesizedFinding,
    deduplicate_findings,
    finding_key,
    normalize_title,
    synthesize_deterministically,
)


def _make_source_finding(
    id: str,
    agent_name: str = "architecture",
    category: FindingCategory = FindingCategory.ARCHITECTURE,
    severity: FindingSeverity = FindingSeverity.MEDIUM,
    title: str = "Example finding",
    evidence_ids: list[str] | None = None,
) -> SourceFinding:
    return SourceFinding(
        id=id,
        agent_name=agent_name,
        category=category,
        severity=severity,
        title=title,
        description=f"Description for {title}",
        impact="Engineering impact description.",
        recommendation="Recommended remediation.",
        confidence=0.9,
        evidence_ids=evidence_ids or ["ev-1234567890abcdef"],
    )


# 1. Deduplication tests


def test_normalize_title() -> None:
    assert normalize_title("  Missing   HTTP  Timeout! ") == "missing http timeout"
    assert normalize_title("No-SQL Injection Risk") == "nosql injection risk"


def test_finding_key_equality() -> None:
    f1 = _make_source_finding("arch:1", title="Missing Timeout", evidence_ids=["ev-1", "ev-2"])
    f2 = _make_source_finding("rel:1", title="missing timeout", evidence_ids=["ev-2", "ev-1"])
    assert finding_key(f1) == finding_key(f2)


def test_deduplicate_findings_identifies_duplicates() -> None:
    f1 = _make_source_finding("arch:1", title="Missing Timeout", evidence_ids=["ev-1"])
    f2 = _make_source_finding("rel:1", title="missing timeout", evidence_ids=["ev-1"])
    f3 = _make_source_finding("sec:1", title="Hardcoded Secret", evidence_ids=["ev-2"])

    groups, alias_map = deduplicate_findings([f1, f2, f3])

    assert len(groups) == 2
    assert alias_map["arch:1"] == ["arch:1", "rel:1"]
    assert alias_map["rel:1"] == ["arch:1", "rel:1"]
    assert alias_map["sec:1"] == ["sec:1"]


# 2. SynthesisValidator tests


def test_validator_accepts_valid_empty_synthesis() -> None:
    validator = SynthesisValidator()
    synthesis = ReviewSynthesis(findings=[], themes=[], executive_summary="No findings.")
    validator.validate(synthesis, source_findings=[])


def test_validator_rejects_findings_when_source_is_empty() -> None:
    validator = SynthesisValidator()
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1"],
                title="Ghost Finding",
                summary="Invented finding",
            )
        ]
    )
    with pytest.raises(SynthesisValidationError, match="produced findings when no source findings"):
        validator.validate(synthesis, source_findings=[])


def test_validator_rejects_finding_count_exceeding_source() -> None:
    f1 = _make_source_finding("arch:1")
    validator = SynthesisValidator()
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(finding_ids=["arch:1"], title="F1", summary="S1"),
            SynthesizedFinding(finding_ids=["arch:1"], title="F2", summary="S2"),
        ]
    )
    with pytest.raises(SynthesisValidationError, match="exceeds source finding count"):
        validator.validate(synthesis, source_findings=[f1])


def test_validator_rejects_empty_finding_ids() -> None:
    f1 = _make_source_finding("arch:1")
    validator = SynthesisValidator()
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(finding_ids=[], title="Invalid", summary="No source"),
        ]
    )
    with pytest.raises(SynthesisValidationError, match="zero source finding IDs"):
        validator.validate(synthesis, source_findings=[f1])


def test_validator_rejects_nonexistent_source_id() -> None:
    f1 = _make_source_finding("arch:1")
    validator = SynthesisValidator()
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(finding_ids=["ghost:99"], title="Invalid", summary="Missing"),
        ]
    )
    with pytest.raises(SynthesisValidationError, match="nonexistent source finding ID 'ghost:99'"):
        validator.validate(synthesis, source_findings=[f1])


def test_validator_rejects_fabricated_evidence() -> None:
    f1 = _make_source_finding("arch:1", evidence_ids=["ev-1234567890abcdef"])
    validator = SynthesisValidator()
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1"],
                title="Valid title",
                summary="Valid summary",
                evidence_ids=["ev-fabricated123456"],
            )
        ]
    )
    with pytest.raises(SynthesisValidationError, match="fabricated evidence ID"):
        validator.validate(synthesis, source_findings=[f1])


def test_validator_rejects_dropped_source_finding() -> None:
    f1 = _make_source_finding("arch:1")
    f2 = _make_source_finding("sec:1", category=FindingCategory.SECURITY)
    validator = SynthesisValidator()
    # Synthesis only references arch:1 and silently dropped sec:1
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1"],
                title="Arch Finding",
                summary="Summary",
                category=FindingCategory.ARCHITECTURE,
                evidence_ids=["ev-1234567890abcdef"],
            )
        ]
    )
    with pytest.raises(SynthesisValidationError, match="dropped without being merged"):
        validator.validate(synthesis, source_findings=[f1, f2])


def test_validator_rejects_theme_with_nonexistent_finding_id() -> None:
    f1 = _make_source_finding("arch:1")
    validator = SynthesisValidator()
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1"],
                title="Arch Finding",
                summary="Summary",
                evidence_ids=["ev-1234567890abcdef"],
            )
        ],
        themes=[
            ReviewTheme(title="Theme", summary="Summary", finding_ids=["nonexistent:1"]),
        ],
    )
    with pytest.raises(
        SynthesisValidationError, match="Theme 0.*references nonexistent finding ID"
    ):
        validator.validate(synthesis, source_findings=[f1])


# 3. Deterministic synthesis tests


def test_deterministic_synthesis_empty() -> None:
    result = synthesize_deterministically([])
    assert result.findings == []
    assert result.themes == []
    assert "No actionable findings" in result.executive_summary


def test_deterministic_synthesis_single_finding() -> None:
    f1 = _make_source_finding("arch:1", evidence_ids=["ev-1"])
    result = synthesize_deterministically([f1])
    assert len(result.findings) == 1
    assert result.findings[0].finding_ids == ["arch:1"]
    assert result.findings[0].evidence_ids == ["ev-1"]
    assert result.findings[0].category == FindingCategory.ARCHITECTURE

    SynthesisValidator().validate(result, [f1])


def test_deterministic_synthesis_merges_exact_duplicates() -> None:
    f1 = _make_source_finding("arch:1", title="Missing Timeout", evidence_ids=["ev-1"])
    f2 = _make_source_finding(
        "rel:1",
        title="missing timeout",
        severity=FindingSeverity.HIGH,
        evidence_ids=["ev-1"],
    )
    result = synthesize_deterministically([f1, f2])
    assert len(result.findings) == 1
    assert sorted(result.findings[0].finding_ids) == ["arch:1", "rel:1"]
    assert result.findings[0].severity == FindingSeverity.HIGH
    assert result.findings[0].evidence_ids == ["ev-1"]

    SynthesisValidator().validate(result, [f1, f2])


def test_deterministic_synthesis_keeps_different_findings_separate() -> None:
    f1 = _make_source_finding("arch:1", title="Missing Timeout", evidence_ids=["ev-1"])
    f2 = _make_source_finding(
        "sec:1",
        category=FindingCategory.SECURITY,
        title="Hardcoded Secret",
        evidence_ids=["ev-2"],
    )
    result = synthesize_deterministically([f1, f2])
    assert len(result.findings) == 2
    SynthesisValidator().validate(result, [f1, f2])


# 4. ReviewSynthesisAgent tests with LLM Mock


def test_agent_synthesizes_empty_findings_without_llm() -> None:
    agent = ReviewSynthesisAgent()
    result = agent.synthesize([])
    assert result.findings == []
    assert "No actionable findings" in result.executive_summary


def test_agent_synthesizes_with_mock_llm_consolidating_findings() -> None:
    f1 = _make_source_finding(
        "rel:1",
        agent_name="reliability",
        category=FindingCategory.RELIABILITY,
        title="HTTP client has no timeout",
        evidence_ids=["ev-1"],
    )
    f2 = _make_source_finding(
        "prod:1",
        agent_name="production_readiness",
        category=FindingCategory.PRODUCTION_READINESS,
        title="External dependency calls have no timeout configuration",
        evidence_ids=["ev-2"],
    )

    mock_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["rel:1", "prod:1"],
                title="Unconfigured HTTP timeouts across external calls",
                summary="Both reliability and production readiness identified missing timeouts.",
                impact="Risk of cascading connection starvation and worker thread exhaustion.",
                recommendation="Enforce mandatory connect and read timeouts on HTTP clients.",
                category=FindingCategory.RELIABILITY,
                severity=FindingSeverity.HIGH,
                evidence_ids=["ev-1", "ev-2"],
            )
        ],
        themes=[
            ReviewTheme(
                title="Resilience and Failure Isolation",
                summary="Multiple findings point to missing timeout controls.",
                finding_ids=["rel:1", "prod:1"],
            )
        ],
        executive_summary=(
            "The review identified critical reliability risks around HTTP client timeouts."
        ),
    )

    mock_llm = MockLLMProvider(mock_response.model_dump_json())
    agent = ReviewSynthesisAgent(llm=mock_llm)

    synthesis = agent.synthesize([f1, f2])

    assert len(synthesis.findings) == 1
    consolidated = synthesis.findings[0]
    assert consolidated.finding_ids == ["prod:1", "rel:1"]
    assert consolidated.title == "Unconfigured HTTP timeouts across external calls"
    assert sorted(consolidated.evidence_ids) == ["ev-1", "ev-2"]
    assert len(synthesis.themes) == 1

    SynthesisValidator().validate(synthesis, [f1, f2])


def test_agent_preserves_dropped_findings_and_evidence() -> None:
    f1 = _make_source_finding("arch:1", title="F1", evidence_ids=["ev-1"])
    f2 = _make_source_finding("sec:1", title="F2", evidence_ids=["ev-2"])

    # LLM accidentally returned only arch:1 and fabricated an evidence ID
    mock_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1"],
                title="Synthesized F1",
                summary="Summary",
                evidence_ids=["ev-1", "ev-fabricated"],
            )
        ],
        executive_summary="Partial synthesis",
    )

    mock_llm = MockLLMProvider(mock_response.model_dump_json())
    agent = ReviewSynthesisAgent(llm=mock_llm)

    synthesis = agent.synthesize([f1, f2])

    # Both findings must be present (sec:1 was rescued)
    assert len(synthesis.findings) == 2
    fids = {fid for sf in synthesis.findings for fid in sf.finding_ids}
    assert "arch:1" in fids
    assert "sec:1" in fids

    # Fabricated evidence was stripped
    first = next(f for f in synthesis.findings if "arch:1" in f.finding_ids)
    assert first.evidence_ids == ["ev-1"]

    SynthesisValidator().validate(synthesis, [f1, f2])


def test_agent_accepts_agent_results_input() -> None:
    f = Finding(
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.HIGH,
        title="Insecure Storage",
        description="Credentials stored insecurely",
        impact="Compromise risk",
        recommendation="Use vault",
        confidence=0.9,
        evidence_ids=["ev-1234567890abcdef"],
    )
    result = AgentResult(
        agent_name="security",
        summary="Security review",
        findings=[f],
    )

    agent = ReviewSynthesisAgent()  # deterministic fallback
    synthesis = agent.synthesize([result])

    assert len(synthesis.findings) == 1
    assert synthesis.findings[0].finding_ids == ["security:1"]
    assert synthesis.findings[0].category == FindingCategory.SECURITY
    assert synthesis.findings[0].severity == FindingSeverity.HIGH


def test_category_preservation_security_cannot_become_performance() -> None:
    f1 = _make_source_finding(
        "sec:1",
        category=FindingCategory.SECURITY,
        title="SQL injection risk",
        evidence_ids=["ev-1"],
    )

    # Synthesis attempts to change category to performance
    mock_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["sec:1"],
                title="SQL injection risk",
                summary="Summary",
                category=FindingCategory.PERFORMANCE,
                evidence_ids=["ev-1"],
            )
        ]
    )

    mock_llm = MockLLMProvider(mock_response.model_dump_json())
    agent = ReviewSynthesisAgent(llm=mock_llm)
    synthesis = agent.synthesize([f1])

    # Category must be preserved from the source finding
    assert synthesis.findings[0].category == FindingCategory.SECURITY


def test_validator_rejects_invented_findings_not_matching_sources() -> None:
    f1 = _make_source_finding("arch:1", title="Finding A", evidence_ids=["ev-1"])
    f2 = _make_source_finding("arch:2", title="Finding B", evidence_ids=["ev-2"])

    validator = SynthesisValidator()
    # Synthesis has 3 findings for 2 source findings (Finding C invented)
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(finding_ids=["arch:1"], title="Finding A", summary="S"),
            SynthesizedFinding(finding_ids=["arch:2"], title="Finding B", summary="S"),
            SynthesizedFinding(finding_ids=["arch:1"], title="Finding C", summary="Invented"),
        ]
    )

    with pytest.raises(SynthesisValidationError, match="exceeds source finding count"):
        validator.validate(synthesis, [f1, f2])


def test_text_report_renders_synthesis() -> None:
    from datetime import UTC, datetime

    from erboard.report.models import ReviewReport
    from erboard.report.text import TextReportRenderer
    from erboard.review.execution import AgentExecutionStatus

    now = datetime.now(UTC)
    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1", "rel:1"],
                title="Consolidated Timeout Finding",
                summary="Summary description",
                category=FindingCategory.RELIABILITY,
                severity=FindingSeverity.HIGH,
                evidence_ids=["ev-1"],
            )
        ],
        themes=[
            ReviewTheme(title="Resilience", summary="Timeout resilience", finding_ids=["arch:1"])
        ],
        executive_summary="Review completed with 1 consolidated finding.",
    )

    report = ReviewReport(
        repository_name="test-repo",
        repository_path="/test",
        provider="gemini",
        model="test-model",
        started_at=now,
        completed_at=now,
        duration_ms=100.0,
        status=AgentExecutionStatus.COMPLETED,
        total_findings=2,
        synthesis=synthesis,
    )

    rendered = TextReportRenderer().render(report)
    assert "Synthesis" in rendered
    assert "Raw findings: 2" in rendered
    assert "Consolidated findings: 1" in rendered
    assert "Themes: 1" in rendered
    assert "Executive Summary: Review completed with 1 consolidated finding." in rendered
    assert "Resilience: Timeout resilience" in rendered
    assert "[high] Consolidated Timeout Finding (sources: arch:1, rel:1)" in rendered


def test_validator_rejects_category_mismatch() -> None:
    f1 = _make_source_finding("sec:1", category=FindingCategory.SECURITY)
    validator = SynthesisValidator()

    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["sec:1"],
                title="Finding",
                summary="Summary",
                category=FindingCategory.PERFORMANCE,
                evidence_ids=["ev-1234567890abcdef"],
            )
        ]
    )

    with pytest.raises(SynthesisValidationError, match="uses category 'performance'"):
        validator.validate(synthesis, [f1])


def test_runner_runs_synthesis_and_records_in_state(tmp_path) -> None:
    from erboard.agents.registry import AgentRegistry
    from erboard.agents.runner import AgentRunner
    from erboard.core.agent import Agent, AgentContext

    class SampleSpecialist(Agent):
        name = "sample-specialist"
        description = "Test specialist"

        @property
        def allowed_finding_categories(self) -> frozenset[FindingCategory]:
            return frozenset({FindingCategory.ARCHITECTURE})

        def should_run(self, context: AgentContext) -> bool:
            return True

        def run(self, context: AgentContext) -> AgentResult:
            ev_id = "ev-1234567890abcdef"
            if context.review_state:
                context.review_state.register_evidence(self.name, {ev_id})
            return AgentResult(
                agent_name=self.name,
                summary="Found an issue",
                findings=[
                    Finding(
                        category=FindingCategory.ARCHITECTURE,
                        severity=FindingSeverity.HIGH,
                        title="Sample finding",
                        description="Description",
                        impact="Impact",
                        recommendation="Fix it",
                        confidence=0.9,
                        evidence_ids=[ev_id],
                    )
                ],
            )

    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")

    runner = AgentRunner(
        AgentRegistry([SampleSpecialist()]),
        provider="gemini",
        model="test-model",
    )

    state = runner.run_review(tmp_path)

    assert state.synthesis is not None
    assert len(state.synthesis.findings) == 1
    assert state.synthesis.findings[0].finding_ids == ["sample-specialist:1"]
    assert state.synthesis.findings[0].title == "Sample finding"
    assert state.synthesis.findings[0].severity == FindingSeverity.HIGH


# ---------------------------------------------------------------------------
# Step 102 — Deterministic deduplication hardening and LLM consolidation tests
# ---------------------------------------------------------------------------


def test_deterministic_synthesis_keeps_same_evidence_different_issues_separate() -> None:
    f1 = _make_source_finding(
        "sec:1",
        category=FindingCategory.SECURITY,
        title="Missing authorization check",
        evidence_ids=["ev-1"],
    )
    f2 = _make_source_finding(
        "api:1",
        category=FindingCategory.API_DESIGN,
        title="Inconsistent error response",
        evidence_ids=["ev-1"],
    )

    result = synthesize_deterministically([f1, f2])

    assert len(result.findings) == 2
    assert {tuple(finding.finding_ids) for finding in result.findings} == {
        ("sec:1",),
        ("api:1",),
    }

    SynthesisValidator().validate(result, [f1, f2])


def test_agent_consolidates_same_issue_with_different_wording() -> None:
    f1 = _make_source_finding(
        "rel:1",
        agent_name="reliability",
        category=FindingCategory.RELIABILITY,
        title="HTTP client has no timeout",
        evidence_ids=["ev-1"],
    )

    f2 = _make_source_finding(
        "prod:1",
        agent_name="production-readiness",
        category=FindingCategory.PRODUCTION_READINESS,
        title="External requests lack timeout controls",
        evidence_ids=["ev-2"],
    )

    mock_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["rel:1", "prod:1"],
                title="External HTTP requests lack timeout controls",
                summary="External HTTP calls do not configure timeouts.",
                impact="Requests may remain blocked longer than intended.",
                recommendation="Configure explicit connection and read timeouts.",
                category=FindingCategory.RELIABILITY,
                severity=FindingSeverity.MEDIUM,
                evidence_ids=["ev-1", "ev-2"],
            ),
        ],
    )

    agent = ReviewSynthesisAgent(
        llm=MockLLMProvider(mock_response.model_dump_json()),
    )

    result = agent.synthesize([f1, f2])

    assert len(result.findings) == 1
    assert result.findings[0].finding_ids == ["prod:1", "rel:1"]
    assert result.findings[0].evidence_ids == ["ev-1", "ev-2"]

    SynthesisValidator().validate(result, [f1, f2])


def test_agent_collapses_repeated_deterministic_duplicate_group() -> None:
    f1 = _make_source_finding(
        "arch:1",
        title="Missing timeout",
        evidence_ids=["ev-1"],
    )
    f2 = _make_source_finding(
        "rel:1",
        title="Missing timeout",
        evidence_ids=["ev-1"],
    )

    mock_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1"],
                title="Missing timeout",
                summary="Timeout configuration is missing.",
                evidence_ids=["ev-1"],
            ),
            SynthesizedFinding(
                finding_ids=["rel:1"],
                title="Missing timeout",
                summary="The same timeout configuration is missing.",
                evidence_ids=["ev-1"],
            ),
        ],
    )

    agent = ReviewSynthesisAgent(
        llm=MockLLMProvider(mock_response.model_dump_json()),
    )

    result = agent.synthesize([f1, f2])

    assert len(result.findings) == 1
    assert result.findings[0].finding_ids == ["arch:1", "rel:1"]
    assert result.findings[0].evidence_ids == ["ev-1"]

    SynthesisValidator().validate(result, [f1, f2])


def test_agent_does_not_inflate_severity_beyond_sources() -> None:
    f1 = _make_source_finding(
        "arch:1",
        severity=FindingSeverity.LOW,
        evidence_ids=["ev-1"],
    )
    f2 = _make_source_finding(
        "rel:1",
        severity=FindingSeverity.MEDIUM,
        evidence_ids=["ev-2"],
    )

    mock_response = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["arch:1", "rel:1"],
                title="Consolidated finding",
                summary="Consolidated summary.",
                category=FindingCategory.ARCHITECTURE,
                severity=FindingSeverity.CRITICAL,
                evidence_ids=["ev-1", "ev-2"],
            ),
        ],
    )

    agent = ReviewSynthesisAgent(
        llm=MockLLMProvider(mock_response.model_dump_json()),
    )

    result = agent.synthesize([f1, f2])

    assert result.findings[0].severity == FindingSeverity.MEDIUM


def test_synthesis_agent_is_provider_agnostic() -> None:
    import erboard.synthesis.agent as synthesis_module

    source = Path(synthesis_module.__file__).read_text(
        encoding="utf-8",
    )

    assert "google.genai" not in source
    assert "openai" not in source
    assert "ollama" not in source


def test_validator_rejects_fabricated_evidence_id() -> None:
    source = _make_source_finding(
        "security:1",
        evidence_ids=["ev-real"],
    )

    synthesis = ReviewSynthesis(
        findings=[
            SynthesizedFinding(
                finding_ids=["security:1"],
                title="Security finding",
                summary="Summary",
                evidence_ids=["ev-real", "ev-fake"],
            ),
        ],
    )

    with pytest.raises(
        SynthesisValidationError,
        match="fabricated evidence ID",
    ):
        SynthesisValidator().validate(
            synthesis,
            [source],
        )


def test_synthesis_prompt_not_duplicated() -> None:
    from erboard.synthesis.prompt import SYNTHESIS_PROMPT

    source = _make_source_finding("arch:1")
    calls: list[dict] = []

    class MockProvider:
        def generate_structured(self, **kwargs):
            calls.append(kwargs)
            return ReviewSynthesis(findings=[], themes=[], executive_summary="Done")

    agent = ReviewSynthesisAgent(llm=MockProvider())
    agent.synthesize([source])

    assert len(calls) == 1
    system_prompt = calls[0].get("system_prompt")
    user_prompt = calls[0].get("user_prompt")
    assert system_prompt == SYNTHESIS_PROMPT
    assert "You are the Review Synthesis Agent" not in user_prompt
    assert "Here are the specialist findings to consolidate:" in user_prompt


def test_synthesis_fallback_on_llm_provider_error() -> None:
    from erboard.llm.errors import LLMProviderError

    source1 = _make_source_finding("arch:1", title="Memory Leak in Cache")
    source2 = _make_source_finding("sec:1", title="SQL Injection in Login")

    class FailingProvider:
        def generate_structured(self, **kwargs):
            raise LLMProviderError("LLM returned invalid JSON.")

    agent = ReviewSynthesisAgent(llm=FailingProvider())
    result = agent.synthesize([source1, source2])

    assert isinstance(result, ReviewSynthesis)
    assert len(result.findings) == 2
    finding_titles = {f.title for f in result.findings}
    assert "Memory Leak in Cache" in finding_titles
    assert "SQL Injection in Login" in finding_titles
    assert len(result.themes) > 0
    assert "Consolidated 2 specialist findings" in result.executive_summary
