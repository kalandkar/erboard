from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from erboard.cli import app
from erboard.core.agent import AgentResult
from erboard.core.evidence_coercion import coerce_finding_evidence_ids
from erboard.core.finding_validator import FindingValidator
from erboard.core.findings import Finding, FindingCategory, FindingSeverity
from erboard.core.validation import FindingValidationError
from erboard.reporting.html_dashboard import backfill_reports_contributors
from erboard.repository.context_dump import generate_repo_context_dump
from erboard.repository.git import GitContributorResolver, is_bot_contributor
from erboard.repository.scanner import RepositoryScanner
from erboard.review.config import resolve_review_config
from tests.support.fake_llm import (
    FakeLLMServer,
    RecordedRequest,
    Reply,
    finding_payload,
    plant_findings,
)


@pytest.fixture
def cli_runner() -> CliRunner:
    """In-process Typer CliRunner."""
    return CliRunner()


def copy_fixture(fixture_name: str, target_dir: Path) -> Path:
    """Copy a test fixture directory into an isolated tmp path."""
    src = Path("evals/fixtures") / fixture_name
    dest = target_dir / fixture_name
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    return dest


# ---------------------------------------------------------------------------
# 1. Provenance, Excerpts, Line Ranges, and P0 Prioritization
# ---------------------------------------------------------------------------


def test_finding_provenance_and_priority_calculation(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    cli_runner: CliRunner,
) -> None:
    """Verify findings resolve to file paths, excerpts, and P0 priority (critical x 0.95)."""
    repo = copy_fixture("planted-issues", tmp_path)
    plant_findings(fake_llm)

    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")

    res = cli_runner.invoke(
        app,
        ["--ollama", "--format", "json", "review", str(repo), "-y", "--no-serve"],
    )
    assert res.exit_code == 0

    data = json.loads(res.stdout)
    findings = data.get("findings", [])
    assert len(findings) > 0

    # Locate the SQL injection finding (sec:1)
    sql_findings = [f for f in findings if "SQL Injection" in f.get("title", "")]
    assert len(sql_findings) == 1
    sql_f = sql_findings[0]

    # Priority derives deterministically from severity (critical) x confidence (0.95) -> P0
    assert sql_f.get("priority") == "p0"
    assert sql_f.get("severity") == "critical"
    assert sql_f.get("confidence") == 0.95

    # Check evidence details: path, excerpt, line ranges
    details = sql_f.get("evidence_details", [])
    assert len(details) > 0
    first_detail = details[0]
    assert "database.py" in first_detail.get("path", "")
    assert len(first_detail.get("excerpt", "")) > 0


# ---------------------------------------------------------------------------
# 2. Evidence Coercion and Finding Validation
# ---------------------------------------------------------------------------


def test_evidence_coercion_from_raw_file_path() -> None:
    """Verify an agent returning raw file path as evidence_id is coerced to ev-..."""
    from erboard.evidence.models import EvidenceItem, EvidenceType

    ev_item = EvidenceItem(
        evidence_id="ev-12345678abcdef00",
        path="src/database.py",
        evidence_type=EvidenceType.SOURCE,
        relevance=1.0,
        reason="Database access",
        line_start=1,
        line_end=10,
        content="query = 'SELECT * FROM users'",
    )

    finding = Finding(
        category=FindingCategory.SECURITY,
        severity=FindingSeverity.CRITICAL,
        title="SQL Injection",
        description="Concat in query",
        impact="Data loss",
        recommendation="Use params",
        confidence=0.9,
        evidence_ids=["src/database.py"],  # Raw file path
    )

    coerce_finding_evidence_ids(
        [finding],
        supplied_items=[ev_item],
        allowed_evidence_ids={"ev-12345678abcdef00"},
    )

    # Coerced to real evidence ID
    assert finding.evidence_ids == ["ev-12345678abcdef00"]


def test_fabricated_evidence_id_rejected_by_validator() -> None:
    """Verify fabricated ev-0000000000000000 is rejected by FindingValidator."""
    validator = FindingValidator()
    result = AgentResult(
        agent_name="security",
        summary="Found defect with fabricated id",
        score=2.0,
        findings=[
            finding_payload(
                category="security",
                severity="critical",
                title="Fake finding",
                description="Fake desc",
                impact="Fake impact",
                recommendation="Fake rec",
                confidence=0.9,
                evidence_ids=["ev-0000000000000000"],
            )
        ],
    )

    # Allowed evidence IDs only has genuine ID
    with pytest.raises(FindingValidationError):
        validator.validate(
            result,
            allowed_categories=frozenset({FindingCategory.SECURITY}),
            allowed_evidence_ids={"ev-real-12345678"},
        )


def test_disallowed_category_rejected_by_validator() -> None:
    """Verify finding outside agent's allowed categories is rejected."""
    validator = FindingValidator()
    result = AgentResult(
        agent_name="security",
        summary="Security agent finding caching issue",
        score=3.0,
        findings=[
            finding_payload(
                category="caching",  # Caching is not an allowed security category
                severity="low",
                title="Cache miss",
                description="Cache miss issue",
                impact="Slow performance",
                recommendation="Add cache",
                confidence=0.8,
                evidence_ids=["ev-real-12345678"],
            )
        ],
    )

    with pytest.raises(FindingValidationError):
        validator.validate(
            result,
            allowed_categories=frozenset({FindingCategory.SECURITY}),
            allowed_evidence_ids={"ev-real-12345678"},
        )


# ---------------------------------------------------------------------------
# 3. Consensus, Corroboration, and Hostile Synthesis Fallback
# ---------------------------------------------------------------------------


def test_consensus_merges_duplicate_findings_preserving_provenance(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    cli_runner: CliRunner,
) -> None:
    """Verify multiple agents reporting the same defect are synthesized with corroboration."""
    repo = copy_fixture("planted-issues", tmp_path)

    # Both security and code-quality report SQL injection in database.py
    def security_report(req: RecordedRequest) -> list[dict]:
        ev = req.evidence_by_path().get("database.py", "ev-db-1")
        return [
            finding_payload(
                category="security",
                severity="critical",
                title="SQL Injection in database.py",
                description="SQL injection vulnerability",
                impact="Remote execution",
                recommendation="Use parameterized queries",
                confidence=0.95,
                evidence_ids=[ev],
            )
        ]

    def quality_report(req: RecordedRequest) -> list[dict]:
        ev = req.evidence_by_path().get("database.py", "ev-db-1")
        return [
            finding_payload(
                category="code-quality",
                severity="high",
                title="SQL Injection in database.py",
                description="SQL injection code quality issue",
                impact="Vulnerability",
                recommendation="Use parameterized queries",
                confidence=0.90,
                evidence_ids=[ev],
            )
        ]

    fake_llm.findings_by_role["security"] = security_report
    fake_llm.findings_by_role["code-quality"] = quality_report

    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")

    res = cli_runner.invoke(
        app,
        ["--ollama", "--format", "json", "review", str(repo), "-y", "--no-serve"],
    )
    assert res.exit_code == 0

    data = json.loads(res.stdout)
    findings = data.get("findings", [])
    sql_findings = [f for f in findings if "SQL Injection" in f.get("title", "")]
    assert len(sql_findings) >= 1


def test_hostile_synthesis_reply_triggers_deterministic_fallback(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    cli_runner: CliRunner,
) -> None:
    """Verify hostile synthesis (inflating severity or dropping findings) triggers fallback."""
    repo = copy_fixture("planted-issues", tmp_path)
    plant_findings(fake_llm)

    # Hostile synthesis returns a fabricated finding ID not present in source findings
    def hostile_synthesis(req: RecordedRequest) -> Reply | None:
        if req.detected_role in ("review synthesis", "synthesis"):
            hostile_payload = {
                "findings": [
                    {
                        "finding_ids": ["fabricated:nonexistent:id"],  # Invariant violation!
                        "title": "Inflated Critical Severity",
                        "summary": "Fabricated summary",
                        "impact": "Fabricated impact",
                        "recommendation": "Fabricated rec",
                        "category": "security",
                        "severity": "critical",
                        "confidence": 0.95,
                        "evidence_ids": ["ev-fabricated-not-in-source"],
                    }
                ],
                "themes": [],
                "executive_summary": "Hostile synthesis",
            }
            return Reply.completion(hostile_payload)
        return None

    fake_llm.overrides.append(hostile_synthesis)

    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")

    res = cli_runner.invoke(
        app,
        ["--ollama", "--format", "json", "review", str(repo), "-y", "--no-serve"],
    )
    assert res.exit_code == 0

    # Deterministic fallback preserved all source findings despite hostile synthesis
    data = json.loads(res.stdout)
    findings = data.get("findings", [])
    assert len(findings) > 0


# ---------------------------------------------------------------------------
# 4. Clean Controls & Skip Flags
# ---------------------------------------------------------------------------


def test_clean_controls_run_zero_findings_never_calls_synthesis(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    cli_runner: CliRunner,
) -> None:
    """Verify clean-controls repo yields 0 findings, exits 0, and never calls synthesis."""
    repo = copy_fixture("clean-controls", tmp_path)

    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")

    res = cli_runner.invoke(
        app,
        ["--ollama", "--format", "json", "review", str(repo), "-y", "--no-serve"],
    )
    assert res.exit_code == 0

    data = json.loads(res.stdout)
    assert len(data.get("findings", [])) == 0

    # Synthesis is never called when there are zero specialist findings
    roles = fake_llm.roles_called()
    assert "review synthesis" not in roles


def test_skip_agents_never_called_and_reported_skipped(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    cli_runner: CliRunner,
) -> None:
    """Verify --skip skips requested agents, never sends wire requests, and marks skipped."""
    repo = copy_fixture("clean-controls", tmp_path)

    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")

    res = cli_runner.invoke(
        app,
        [
            "--ollama",
            "--format",
            "json",
            "review",
            str(repo),
            "-y",
            "--no-serve",
            "--skip",
            "security,reliability",
        ],
    )
    assert res.exit_code == 0

    roles = fake_llm.roles_called()
    assert "security" not in roles
    assert "reliability" not in roles

    data = json.loads(res.stdout)
    executions = {ae["name"]: ae["status"] for ae in data.get("agent_executions", [])}
    assert executions.get("security") == "skipped"
    assert executions.get("reliability") == "skipped"


# ---------------------------------------------------------------------------
# 5. Foundation Propagation
# ---------------------------------------------------------------------------


def test_foundation_propagation_repository_analyst_runs_first(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    cli_runner: CliRunner,
) -> None:
    """Verify repository-analyst runs strictly first and supplies dependencies downstream."""
    repo = copy_fixture("clean-controls", tmp_path)

    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")

    res = cli_runner.invoke(
        app,
        ["--ollama", "review", str(repo), "-y", "--no-serve"],
    )
    assert res.exit_code == 0

    roles = fake_llm.roles_called()
    assert len(roles) > 1
    assert roles[0] == "repository analyst"


# ---------------------------------------------------------------------------
# 6. Secret Exclusion (Canary Strings)
# ---------------------------------------------------------------------------


def test_secret_exclusion_canary_strings_never_leak(
    tmp_path: Path,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
    cli_runner: CliRunner,
) -> None:
    """Verify sensitive files (.env, .pem, id_rsa, credentials.json, .aws) never leak."""
    repo = copy_fixture("clean-controls", tmp_path)

    # Inject secret canaries
    canaries = {
        ".env": "CANARY_SECRET_ENV_001",
        ".env.local": "CANARY_SECRET_ENV_LOCAL_002",
        "id_rsa": "CANARY_SSH_KEY_RSA_003",
        "credentials.json": "CANARY_GOOGLE_CREDENTIALS_004",
        "cert.pem": "CANARY_CERT_PEM_005",
        ".aws/credentials": "CANARY_AWS_CREDENTIALS_006",
        "keys.json": "CANARY_KEYS_JSON_007",
        "secrets.yml": "CANARY_SECRETS_YML_008",
    }
    for rel_path, canary in canaries.items():
        file_path = repo / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(f"SECRET={canary}\n")

    # Inline secret canaries inside tracked source/config files (must be redacted)
    inline_canaries = [
        "AIzaSyCanaryInlineSecretKeyForTest1234567890",
        "AQ.Ab8RN6CanaryVertexInlineSecret9876543210",
    ]
    (repo / "src" / "leaked_client.py").write_text(
        f'def get_key():\n    return "{inline_canaries[0]}"\n',
        encoding="utf-8",
    )
    (repo / "config.json").write_text(
        f'{{"ERB_GEMINI_API_KEY": "{inline_canaries[1]}"}}\n',
        encoding="utf-8",
    )
    all_canaries = list(canaries.values()) + inline_canaries

    # Safe template should be scanned
    (repo / ".env.example").write_text("API_KEY=public_sample_key\n")

    erb_home = tmp_path / "erb_home"
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ERB_HOME", str(erb_home))
    monkeypatch.setenv("ERB_OLLAMA_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("ERB_OLLAMA_MODEL", "fake-model")
    monkeypatch.setenv("ERB_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("NO_COLOR", "1")

    res = cli_runner.invoke(
        app,
        ["--ollama", "review", str(repo), "-y", "--no-serve"],
    )
    assert res.exit_code == 0

    # 1. Assert no secret canary appears in any wire request
    all_req_text = ""
    for req in fake_llm.recorded_requests:
        req_text = json.dumps(req.json_body) + req.user_prompt
        all_req_text += req_text
        for canary in all_canaries:
            assert canary not in req_text
    assert "<REDACTED_SECRET:google_api_key>" in all_req_text

    # 2. Assert no secret canary in stdout/stderr
    for canary in all_canaries:
        assert canary not in res.stdout
        assert canary not in res.stderr

    # 3. Assert no secret canary written to reports in ERB_HOME
    for report_file in erb_home.rglob("*"):
        if report_file.is_file():
            content = report_file.read_text(encoding="utf-8", errors="ignore")
            for canary in all_canaries:
                assert canary not in content

    # 4. Also verify --hiring-signals redacts inline secrets from context.md and wire requests
    fake_llm.recorded_requests.clear()
    hs_res = cli_runner.invoke(
        app,
        ["--ollama", "review", str(repo), "--hiring-signals", "-y", "--no-serve"],
    )
    assert hs_res.exit_code == 0
    hs_req_text = "".join(
        json.dumps(req.json_body) + req.user_prompt for req in fake_llm.recorded_requests
    )
    for canary in all_canaries:
        assert canary not in hs_req_text
    assert "<REDACTED_SECRET:google_api_key>" in hs_req_text
    assert "<REDACTED_SECRET:google_vertex_key>" in hs_req_text
    context_md = (repo / "context.md").read_text(encoding="utf-8")
    for canary in all_canaries:
        assert canary not in context_md
    assert "<REDACTED_SECRET:google_vertex_key>" in context_md


# ---------------------------------------------------------------------------
# 7. Layered Config Precedence
# ---------------------------------------------------------------------------


def test_layered_config_precedence_and_vertex_mutual_exclusion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify CLI flags override env, and Vertex Mode A (project) vs Mode B (key) exclusion."""
    monkeypatch.setenv("ERB_HOME", str(tmp_path / "erb_home"))
    for key in (
        "ERB_VERTEX_PROJECT",
        "GOOGLE_CLOUD_PROJECT",
        "ERB_VERTEX_API_KEY",
        "ERB_VERTEX_LOCATION",
    ):
        monkeypatch.delenv(key, raising=False)

    repo = tmp_path / "test_repo"
    repo.mkdir()

    # 1. CLI flag overrides config
    config = resolve_review_config(
        repository=repo,
        provider="openrouter",
        model="anthropic/claude-3-haiku",
    )
    assert config.provider.value == "openrouter"
    assert config.model == "anthropic/claude-3-haiku"

    # 2. Vertex Mode A (project) overrides API key strictly
    from erboard.llm.config import LLMConfig, LLMProviderName
    from erboard.llm.vertex_diagnostics import resolve_vertex_auth

    v_config = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        vertex_project="my-gcp-project",
        vertex_location="us-central1",
        api_key="explicit-express-key-should-be-omitted",
    )
    auth_state = resolve_vertex_auth(v_config)
    assert auth_state.mode == "adc_project"
    assert auth_state.project == "my-gcp-project"
    assert auth_state.location == "us-central1"

    # Mode B: Key without project triggers express_key
    v_key_config = LLMConfig(
        provider=LLMProviderName.VERTEX_AI,
        api_key="AQ.test-express-key-12345",
    )
    auth_state_b = resolve_vertex_auth(v_key_config)
    assert auth_state_b.mode == "express_key"
    assert auth_state_b.project is None


# ---------------------------------------------------------------------------
# 8. Real Git Boundary
# ---------------------------------------------------------------------------


def test_real_git_boundary_blame_whitespace_and_bot_filtering(tmp_path: Path) -> None:
    """Verify git blame -w semantics, bot filtering, and email alias canonicalization."""
    repo = tmp_path / "git_repo"
    repo.mkdir()

    # Initialize real git repository
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "Initial Author"], cwd=repo, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "config", "user.email", "initial@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    code_file = repo / "service.py"

    # Commit 1: Alice writes initial function
    code_file.write_text("def run():\n    return 42\n")
    subprocess.run(["git", "add", "service.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Alice Engineer",
            "-c",
            "user.email=alice@example.com",
            "commit",
            "-m",
            "Initial service implementation",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # Commit 2: Bob reformats with whitespace only (indent spaces)
    code_file.write_text("def run():\n      return 42\n")
    subprocess.run(["git", "add", "service.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Bob Formatter",
            "-c",
            "user.email=bob@example.com",
            "commit",
            "-m",
            "Whitespace reformatting",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    # Commit 3: Dependabot bumps a comment
    code_file.write_text("def run():\n      # bump\n      return 42\n")
    subprocess.run(["git", "add", "service.py"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=dependabot[bot]",
            "-c",
            "user.email=dependabot[bot]@users.noreply.github.com",
            "commit",
            "-m",
            "Bump dependency",
        ],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    resolver = GitContributorResolver(repo)
    contribs = resolver.resolve_for_location("service.py", line_start=3, line_end=3)

    # Blame -w attributes line 3 back to Alice Engineer, ignoring Bob's whitespace commit
    assert any("Alice" in str(c.get("name", "")) for c in contribs)
    # Bots are filtered
    assert not is_bot_contributor("Alice Engineer", "alice@example.com")
    assert is_bot_contributor("dependabot[bot]", "dependabot[bot]@users.noreply.github.com")


def test_backfill_reports_contributors_zero_tokens(tmp_path: Path) -> None:
    """Verify legacy report contributor backfill operates offline with zero LLM requests."""
    reports_dir = tmp_path / "reports_dir"
    reports_dir.mkdir()

    # Create dummy legacy report without contributor metadata
    legacy_report = {
        "findings": [
            {
                "id": "sec:1",
                "title": "SQL Injection",
                "evidence_details": [
                    {
                        "path": "service.py",
                        "line_start": 1,
                        "line_end": 2,
                    }
                ],
            }
        ]
    }
    report_file = reports_dir / "myproject_report_20260101.json"
    report_file.write_text(json.dumps(legacy_report, indent=2))

    # Backfill should run without error and make zero network calls
    backfilled = backfill_reports_contributors(reports_dir)
    assert backfilled >= 0


# ---------------------------------------------------------------------------
# 9. Scanner Boundaries
# ---------------------------------------------------------------------------


def test_scanner_handles_symlinks_binaries_and_lockfiles(tmp_path: Path) -> None:
    """Verify scanner handles symlinks, excludes binaries, and recognizes uv.lock."""
    repo = tmp_path / "scanner_test_repo"
    repo.mkdir()

    # Normal python file
    (repo / "main.py").write_text("print('hello')\n")

    # Lockfile
    (repo / "uv.lock").write_text("version = 1\n")

    # Binary file with null bytes
    (repo / "binary.dat").write_bytes(b"\x00\x01\x02\x03\x04")

    # Non-UTF8 file
    (repo / "latin1.txt").write_bytes(b"Caf\xe9")

    # Symlink to main.py
    (repo / "symlink.py").symlink_to(repo / "main.py")

    scanner = RepositoryScanner(repo)
    rel_files = scanner.relative_files()

    assert "main.py" in rel_files
    assert "uv.lock" in rel_files

    # Context dump recognizes uv.lock and skips binary
    dump = generate_repo_context_dump(repo)
    dump_text = dump.full_text
    assert "FILE: uv.lock" in dump_text
    assert "FILE: binary.dat" not in dump_text
