from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from rich.console import Console

from erb.agents.runner import AgentRunner
from erb.core.agent import Agent, AgentContext, AgentResult
from erb.core.findings import Finding, FindingCategory, FindingSeverity
from erb.llm.models import LLMUsage
from erb.llm.mock import MockLLMProvider
from erb.llm.providers.gemini import GeminiProvider
from erb.llm.providers.ollama import OllamaProvider
from erb.llm.providers.openrouter import OpenRouterProvider
from erb.llm.service import LLMService
from erb.progress import (
    AgentCompleted,
    CLIProgressReporter,
    ReviewCompleted,
    SynthesisCompleted,
)
from erb.reporting import FinalReviewReport, ReportFormatter, ReviewStatistics
from erb.review.state import ReviewState
from erb.repository.intelligence import RepositoryIntelligence


class DummyUsageAgent(Agent):
    """Test agent for verifying token usage tracking."""

    def __init__(self, name: str, usage: LLMUsage | None = None) -> None:
        self.name = name
        self.description = f"Dummy agent {name}"
        self.configured_usage = usage

    @property
    def dependencies(self) -> list[str]:
        return []

    @property
    def allowed_finding_categories(self) -> frozenset[FindingCategory]:
        return frozenset({FindingCategory.ARCHITECTURE, FindingCategory.GENERAL})

    def should_run(self, context: AgentContext) -> bool:
        return True

    def run(self, context: AgentContext) -> AgentResult:
        ev_id = f"ev-{self.name}"
        if context.review_state:
            context.review_state.register_evidence(self.name, {ev_id})

        return AgentResult(
            agent_name=self.name,
            summary=f"Result for {self.name}",
            findings=[
                Finding(
                    category=FindingCategory.ARCHITECTURE,
                    severity=FindingSeverity.LOW,
                    title=f"Finding from {self.name}",
                    description="Test description",
                    impact="Test impact",
                    recommendation="Test recommendation",
                    confidence=1.0,
                    evidence_ids=[ev_id],
                )
            ],
            usage=self.configured_usage,
        )


def test_llm_usage_addition() -> None:
    """Verify that LLMUsage instances can be summed together correctly."""
    u1 = LLMUsage(input_tokens=100, output_tokens=50, total_tokens=150)
    u2 = LLMUsage(input_tokens=200, output_tokens=75, total_tokens=275)

    combined = u1 + u2
    assert combined.input_tokens == 300
    assert combined.output_tokens == 125
    assert combined.total_tokens == 425

    # Adding None returns a copy
    copy_u1 = u1 + None
    assert copy_u1.input_tokens == 100
    assert copy_u1.output_tokens == 50
    assert copy_u1.total_tokens == 150

    # Partial / None field additions
    u3 = LLMUsage(input_tokens=50, output_tokens=None, total_tokens=50)
    u4 = LLMUsage(input_tokens=None, output_tokens=25, total_tokens=25)
    mixed = u3 + u4
    assert mixed.input_tokens == 50
    assert mixed.output_tokens == 25
    assert mixed.total_tokens == 75


def test_openrouter_extract_usage() -> None:
    """Verify that OpenRouterProvider extracts usage correctly from standard OpenAI response format."""
    mock_resp = MagicMock()
    mock_resp.usage.prompt_tokens = 450
    mock_resp.usage.completion_tokens = 120
    mock_resp.usage.total_tokens = 570

    usage = OpenRouterProvider._extract_usage(mock_resp)
    assert usage is not None
    assert usage.input_tokens == 450
    assert usage.output_tokens == 120
    assert usage.total_tokens == 570

    # Handles missing usage gracefully
    mock_empty = MagicMock()
    mock_empty.usage = None
    assert OpenRouterProvider._extract_usage(mock_empty) is None


def test_ollama_extract_usage() -> None:
    """Verify that OllamaProvider extracts token usage correctly."""
    mock_resp = MagicMock()
    mock_resp.usage.prompt_tokens = 320
    mock_resp.usage.completion_tokens = 85
    mock_resp.usage.total_tokens = 405

    usage = OllamaProvider._extract_usage(mock_resp)
    assert usage is not None
    assert usage.input_tokens == 320
    assert usage.output_tokens == 85
    assert usage.total_tokens == 405

    # Handles missing usage
    mock_empty = MagicMock()
    mock_empty.usage = None
    assert OllamaProvider._extract_usage(mock_empty) is None


def test_gemini_extract_usage() -> None:
    """Verify that GeminiProvider extracts usage from usage_metadata."""
    mock_resp = MagicMock()
    mock_resp.usage_metadata.prompt_token_count = 1200
    mock_resp.usage_metadata.candidates_token_count = 350
    mock_resp.usage_metadata.total_token_count = 1550

    usage = GeminiProvider._extract_usage(mock_resp)
    assert usage is not None
    assert usage.input_tokens == 1200
    assert usage.output_tokens == 350
    assert usage.total_tokens == 1550


def test_llm_service_usage_forwarding() -> None:
    """Verify that LLMService delegates usage tracking to provider."""
    mock_provider = MockLLMProvider(
        usage=LLMUsage(input_tokens=10, output_tokens=20, total_tokens=30)
    )
    service = LLMService(mock_provider)

    assert service.last_usage is not None
    assert service.last_usage.total_tokens == 30
    assert service.get_last_usage() == service.last_usage

    service.reset_usage()
    assert service.last_usage is None


def test_runner_token_tracking_end_to_end(tmp_path: Path) -> None:
    """Verify that AgentRunner collects token usage for each agent, synthesis, and computes the total."""
    (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")

    usage_agent1 = LLMUsage(input_tokens=500, output_tokens=100, total_tokens=600)
    usage_agent2 = LLMUsage(input_tokens=800, output_tokens=200, total_tokens=1000)
    usage_synthesis = LLMUsage(input_tokens=1200, output_tokens=300, total_tokens=1500)

    agent1 = DummyUsageAgent("spec-1", usage=usage_agent1)
    agent2 = DummyUsageAgent("spec-2", usage=usage_agent2)

    # Provider configured with usage for synthesis
    mock_llm = MockLLMProvider(
        '{"summary": "Consolidated", "themes": [], "findings": []}',
        usage=usage_synthesis,
    )

    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    runner = AgentRunner(
        agents=[agent1, agent2],
        profile="quality",
        llm=mock_llm,
        progress=reporter,
    )

    state = runner.run_review(tmp_path)

    # Verify execution object tracked step and total usage
    assert state.execution is not None
    agents_by_name = {a.agent_name: a for a in state.execution.agents}
    assert agents_by_name["spec-1"].usage == usage_agent1
    assert agents_by_name["spec-2"].usage == usage_agent2

    # Synthesis usage
    assert state.execution.synthesis_usage is not None
    assert state.execution.synthesis_usage.total_tokens == 1500

    # Total usage = 600 + 1000 + 1500 = 3100
    assert state.execution.total_usage is not None
    assert state.execution.total_usage.input_tokens == 500 + 800 + 1200
    assert state.execution.total_usage.output_tokens == 100 + 200 + 300
    assert state.execution.total_usage.total_tokens == 3100

    # Verify emitted events received usage
    completed_events = [e for e in reporter.events if isinstance(e, AgentCompleted)]
    by_name = {e.agent_name: e for e in completed_events}
    assert by_name["spec-1"].usage == usage_agent1
    assert by_name["spec-2"].usage == usage_agent2

    synth_event = next(e for e in reporter.events if isinstance(e, SynthesisCompleted))
    assert synth_event.usage is not None
    assert synth_event.usage.total_tokens == 1500

    review_event = next(e for e in reporter.events if isinstance(e, ReviewCompleted))
    assert review_event.total_usage is not None
    assert review_event.total_usage.total_tokens == 3100

    # Verify terminal output contains token strings
    rendered = output_stream.getvalue()
    assert "600 total: 500 input, 100 output" in rendered
    assert "1k total: 800 input, 200 output" in rendered
    assert "1.5k total: 1.2k input, 300 output" in rendered
    assert "Input tokens (prompt):      2,500" in rendered
    assert "Output tokens (completion):  600" in rendered
    assert "Total tokens:               3,100" in rendered


def test_cli_progress_reporter_token_formatting() -> None:
    """Verify that CLIProgressReporter formats step and total tokens cleanly."""
    output_stream = io.StringIO()
    console = Console(file=output_stream, force_terminal=False)
    reporter = CLIProgressReporter(console=console)

    reporter.on_event(
        AgentCompleted(
            agent_name="architecture",
            index=1,
            total=2,
            duration=3.5,
            finding_count=2,
            usage=LLMUsage(input_tokens=12000, output_tokens=1500, total_tokens=13500),
        )
    )
    reporter.on_event(
        SynthesisCompleted(
            duration=2.1,
            finding_count=2,
            usage=LLMUsage(input_tokens=4000, output_tokens=800, total_tokens=4800),
        )
    )
    reporter.on_event(
        ReviewCompleted(
            duration=5.6,
            finding_count=2,
            successful_agents=1,
            failed_agents=0,
            total_usage=LLMUsage(input_tokens=16000, output_tokens=2300, total_tokens=18300),
        )
    )

    rendered = output_stream.getvalue()
    # Step tokens formatted with Option B (total: input, output)
    assert "13.5k total: 12k input, 1.5k output" in rendered
    assert "4.8k total: 4k input, 800 output" in rendered
    # Total tokens in final banner with 3-line format
    assert "Input tokens (prompt):      16,000" in rendered
    assert "Output tokens (completion):  2,300" in rendered
    assert "Total tokens:               18,300" in rendered


def test_reporting_models_and_formatter_with_tokens() -> None:
    """Verify that FinalReviewReport and ReportFormatter include token usage in terminal and JSON outputs."""
    report = FinalReviewReport(
        repository="test-repo",
        executive_summary="Review completed successfully.",
        statistics=ReviewStatistics(
            agents_executed=3,
            raw_findings=2,
            consolidated_findings=2,
            themes=1,
            total_tokens=15400,
            prompt_tokens=13000,
            completion_tokens=2400,
        ),
        total_usage=LLMUsage(
            input_tokens=13000,
            output_tokens=2400,
            total_tokens=15400,
        ),
    )

    formatter = ReportFormatter()
    terminal_out = formatter.format_terminal(report)
    assert "Total tokens:          15,400" in terminal_out

    import json
    json_out = formatter.format_json(report)
    data = json.loads(json_out)
    assert data["statistics"]["total_tokens"] == 15400
    assert data["statistics"]["prompt_tokens"] == 13000
    assert data["statistics"]["completion_tokens"] == 2400
    assert data["total_usage"]["total_tokens"] == 15400
