# Engineering Review Board

AI-powered engineering review system for evaluating software repositories across production engineering disciplines.

---

## Overview

**Engineering Review Board (ERB)** is an automated engineering review framework. Rather than acting as a simple code wrapper or generic prompt assistant, ERB uses specialized review agents—each focused on a specific engineering discipline—operating on static repository intelligence and structured code evidence.

Specialist findings are consolidated and synthesized by a dedicated synthesis agent to eliminate duplicates, identify cross-cutting architectural themes, and derive actionable priorities. The resulting findings can then be evaluated against deterministic quality gates (`--fail-on`) to enforce engineering standards in local development and continuous integration.

```text
Repository
    ↓
Static Analysis & Evidence Selection
    ↓
Profile Resolution & Dependency Ordering
    ↓
Specialist Agent Execution
    ↓
Finding Synthesis & Theme Consolidation
    ↓
Review Policy Quality Gate Evaluation
    ↓
Terminal Display or Machine-Readable JSON
```

---

## Key Features

- **25 Implemented Review Agents**: Dedicated agents across architecture, reliability, performance, security, data, DevOps, and code quality.
- **Context-Aware Auto Profile**: Default `--profile auto` detects project type (service, CLI, worker, frontend, library, …) and selects only the relevant agents, eliminating noise and reducing token costs.
- **Configurable Agent Selection**: `~/.erb/agent_config.json` (auto-created on first run) defines which agents run per project type and under which signals (CI/infra, AI/LLM, database, event-messaging). Supports a 4-tier fallback hierarchy: CLI override → target-repo config → user global config → built-in defaults.
- **Dependency-First Execution**: Automatic topological ordering of agents ensures foundation analysis precedes specialist evaluation.
- **Profile-Aware Execution**: Target specific engineering concerns (`--profile security`, `--profile quality`) or force all 25 agents (`--profile full`).
- **Multi-Profile Support**: Combine multiple profiles with automatic agent deduplication and unified reporting.
- **Agent Skip**: Exclude individual agents at runtime with `--skip <name>` without changing your profile.
- **Evidence-Based Findings**: Findings are grounded in repository evidence keys, paths, and content slices.
- **Finding Synthesis**: Deduplicates overlapping specialist findings across agents and preserves provenance (`finding_ids`) using the review synthesis agent.
- **Objective Priority Derivation**: Deterministically calculates finding priorities (`P0` through `P3`) based on severity and evidence confidence.
- **CI/CD Quality Gates**: Configurable failure thresholds (`--fail-on <severity>`) with deterministic exit codes.
- **Multiple Providers**: Built-in support for Google Gemini, OpenRouter, and local Ollama inference.
- **Live Progress & Clean Cancellation**: Real-time terminal progress indicators with graceful `Ctrl+C` cancellation and terminal restoration.
- **Unified Reporting**: Dual-mode reporting with identical review models across Rich terminal output and structured JSON.

---

## Installation

ERB can be installed globally as a standalone CLI tool or set up locally for development.

### Option A: One-Line Installer (Recommended)

Install ERB globally with a single command on Linux, macOS, or WSL:

```bash
curl -fsSL https://raw.githubusercontent.com/kaustubh-26/engineering-review-board/main/install.sh | bash
```

The installer automatically detects `uv`, `pipx`, or standard Python `>= 3.13`, installs the standalone executable to `~/.local/bin/erb`, and prompts to configure your credentials.

### Option B: Global Install via `uv tool` or `pipx`

```bash
# Using uv (fastest)
uv tool install engineering-review-board

# Or directly from GitHub
uv tool install git+https://github.com/kaustubh-26/engineering-review-board.git

# Using pipx
pipx install engineering-review-board
```

### Option C: Local Repository Setup (Development)

```bash
git clone https://github.com/kaustubh-26/engineering-review-board.git
cd engineering-review-board
uv sync
```

To link your local development build globally to `~/.local/bin/erb` in **editable mode** (so any changes you make in this repository take effect immediately everywhere in your shell):

```bash
# Install / link locally in editable mode
uv tool install --reinstall --editable .
```

You can now run `erb` globally anywhere on your system:

```bash
cd /path/to/any-repo
erb review .
```

### Uninstallation

To cleanly remove ERB from your system:

```bash
# One-line uninstaller (handles uv tool, pipx, standalone venv, and binary cleanup)
curl -fsSL https://raw.githubusercontent.com/kaustubh-26/engineering-review-board/main/uninstall.sh | bash

# From cloned repository
./uninstall.sh

# Complete wipe (removes binary + ~/.erb credentials, config, and reports)
./uninstall.sh --purge

# Or using package managers directly
uv tool uninstall engineering-review-board
# or: pipx uninstall engineering-review-board
```

---

## Configuration & Layered Environment Resolution

ERB resolves configuration with a 3-tier precedence hierarchy:

```text
1. Shell Process Environment (Highest priority: export ERB_GEMINI_API_KEY=...)
       ↓
2. Target Repository .env (<target-repo>/.erb/.env or <target-repo>/.env)
       ↓
3. Global User Configuration (~/.erb/.env, configured via 'erb setup')
```

### Interactive Setup (`erb setup`)

Run the interactive setup wizard to configure your default LLM provider, API keys, and models. Settings are saved to `~/.erb/.env`:

```bash
erb setup
```

You can also run setup non-interactively in scripts or CI:

```bash
erb setup --provider gemini --api-key "$GEMINI_API_KEY" --non-interactive
```

---

## Quick Start

Once installed globally, you can run `erb` from any directory without `uv run`:

1. **Configure credentials** (if you haven't already):

   ```bash
   erb setup
   # Or export in your shell:
   export ERB_GEMINI_API_KEY="your-gemini-api-key"
   ```

2. **Run a review on any repository or directory**:

   ```bash
   erb review .
   # Or review any specific path:
   erb review /path/to/my-project
   ```

3. **Run a focused quality review**:

   ```bash
   erb review . --profile quality
   ```

4. **Run a security review with CI quality gates**:

   ```bash
   erb review . --profile security --fail-on high
   ```

---

## CLI Usage

The ERB CLI entry point is `erb` (run with `uv run erb` or installed directly).

### Commands

| Command | Arguments | Description |
| :--- | :--- | :--- |
| `erb review` | `<repository>` | Execute an AI engineering review on the target directory. |
| `erb dashboard` | `[repository]` | Open or serve the local HTML report dashboard (`report.html` or `hiring-signals-report.html`). |
| `erb reports` | `[repository]` | Alias for `erb dashboard` — view and compare historical evaluation reports. |
| `erb analyze` | `<repository>` | Perform static repository analysis and output structure intelligence as JSON. |
| `erb evidence` | `<repository>` | Extract and display structured repository evidence items as JSON. |
| `erb setup` | *None* | Interactive first-time setup for LLM provider API keys and default models. |
| `erb completion` | `[install\|show\|uninstall]` | Install, display, or manage terminal autocomplete scripts (bash, zsh, fish). |
| `erb hello` | *None* | Verify CLI availability and configuration. |
| `erb version` | *None* | Display the installed ERB version. |

---

### Terminal Autocomplete (<Space> & <Tab>)

ERB includes a zero-latency terminal autocomplete experience for `bash`, `zsh`, and `fish` triggered on `<Space>` and `<Tab>`, featuring a Royal Blue highlight theme and commands ordered by practical relevance:

```text
$ erb █
┌──────────────────────────────────────────────────────────────────────────┐
│ ▸ review      Execute an AI engineering review on the target directory   │ ← Highlighted in Royal Blue (#2563eb)
│   dashboard   Open or serve the local HTML report dashboard              │
│   reports     View and compare historical evaluation reports             │
│   setup       Interactive setup for LLM provider API keys and models     │
│   analyze     Perform static repository analysis and output JSON         │
│   evidence    Extract and display structured repository evidence JSON    │
│   completion  Install or manage terminal autocomplete scripts            │
│   version     Display the installed ERB version                          │
│   hello       Verify CLI availability and configuration                  │
└──────────────────────────────────────────────────────────────────────────┘
(Press <Tab> to insert 'review', or use ↑/↓ arrows to select)
```

#### Autocomplete Management

```bash
# Auto-detect shell and install completions
erb completion install

# Install for a specific shell
erb completion install bash
erb completion install zsh
erb completion install fish

# Display completion script to stdout
erb completion show zsh

# Uninstall completions and remove shell hooks
erb completion uninstall
```

---

### `erb review` Options

```bash
uv run erb review [OPTIONS] {repository}
```

| Option | Flag(s) | Allowed Values | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| **Profile** | `--profile` | `auto`, `full`, `quality`, or domain profile | `auto` | Review profile to execute. `auto` selects agents based on repository context. `full` runs all 24 defect specialist agents. |
| **Hiring Signals** | `--hiring-signals`, `--no-hiring-signals` | *Flag* | *Disabled by default* | Run the isolated full-repository Hiring Signals assessment workflow (generates `context.md`, chunked analysis, and opens `hiring-signals-report.html`). |
| **Skip Agents** | `--skip` | Agent name(s) | *None* | Skip individual agents. Accepts a comma-separated list or repeatable flag (e.g., `--skip devops --skip caching`). |
| **Agent Config** | `--agent-config` | File path | *See hierarchy* | Path to a custom `agent_config.json`. Overrides the automatic config lookup hierarchy. |
| **Quality Gate** | `--fail-on` | `none`, `info`, `low`, `medium`, `high`, `critical` | `none` | Fail with exit code 1 when findings meet or exceed this severity. |
| **Format** | `--format`, `--output-format` | `terminal`, `json`, `text` | `terminal` | Output report format. |
| **Output File** | `--output`, `-o` | File path | *stdout* | Write report to file instead of standard output. |
| **Provider** | `--gemini` | *Flag* | *Default* | Use Google Gemini provider. |
| | `--openrouter` | *Flag* | *False* | Use OpenRouter provider. |
| | `--ollama` | *Flag* | *False* | Use local Ollama provider. |
| **Model** | `--model` | String | *Provider default* | Override the default LLM model name. |
| **Serve Dashboard** | `--serve`, `--open` / `--no-serve`, `--no-open` | *Flag* | *Interactive terminal* | Serve the HTML dashboard locally via HTTP and open in the default browser. |
| **Refresh UI** | `--refresh-ui` | *Flag* | `False` | Force regenerate HTML/CSS/JS dashboard assets without re-running LLM review. |
| **Resume Checkpoint**| `--resume` / `--no-resume` | *Flag* | `True` | Resume review from a previous checkpoint if available. |
| **Fresh Start** | `--fresh` | *Flag* | `False` | Discard existing checkpoint and start a completely fresh review. |
| **Fail Fast** | `--fail-fast` | *Flag* | `False` | Abort review immediately if any specialist agent fails. |
| **Debug** | `--debug` | *Flag* | `False` | Emit diagnostics (provider timing, retry events, Ollama thinking trace) to stderr. |

*(Note: Provider flags, `--model`, and `--debug` can also be specified before the subcommand, e.g., `erb --debug review .`)*

---

## LLM Providers

ERB includes a configuration-driven provider layer supporting cloud and local inference:

| Provider | CLI Selection | Default Model | Required API Key | Optional Environment Variables |
| :--- | :--- | :--- | :--- | :--- |
| **Google Gemini** | `--gemini` *(default)* | `gemini-3.1-flash-lite` | `ERB_GEMINI_API_KEY` | `ERB_GEMINI_MODEL`, `ERB_LLM_MODEL` |
| **OpenRouter** | `--openrouter` | `google/gemini-2.5-flash` | `ERB_OPENROUTER_API_KEY` | `ERB_OPENROUTER_MODEL`, `ERB_OPENROUTER_BASE_URL` |
| **Ollama** | `--ollama` | `qwen3.5:9b` | *None (Local)* | `ERB_OLLAMA_MODEL`, `ERB_OLLAMA_BASE_URL` |

### Provider Examples

Using Google Gemini with default model:
```bash
export ERB_GEMINI_API_KEY="..."
uv run erb review .
```

Using OpenRouter with a custom model:
```bash
export ERB_OPENROUTER_API_KEY="..."
uv run erb --openrouter --model anthropic/claude-3.5-sonnet review .
```

Using local Ollama:
```bash
# Ensure ollama is running locally: ollama serve
uv run erb --ollama review .
```

---

## Review Profiles

### Profiles vs. Agents

- **Agent**: An individual specialized reviewer focusing on a single engineering concern (e.g., `architecture`, `caching`, `security`).
- **Profile**: A predefined execution scope that resolves one or more agents. Foundation agents (such as `repository-analyst`) are resolved automatically as prerequisites.

### Available Profiles

| Profile | Category / Scope | Resolved Agents |
| :--- | :--- | :--- |
| `auto` *(default)* | Context-Aware | Detects project type and signals; selects only the relevant agents automatically. |
| `full` | Comprehensive | Executes all 25 registered agents unconditionally. |
| `quality` | Composite Quality | `architecture`, `code-quality`, `maintainability`, `api-design` |
| `architecture` | Architecture Group | `architecture`, `api-design` |
| `performance` | Performance Group | `performance`, `scalability` |
| `reliability` | Reliability Group | `reliability`, `distributed-systems`, `event-driven-systems` |
| `security` | Application Security | `security` |
| `dependency-security` | Supply Chain | `dependency-security` |
| `data-architecture` | Data Layer | `data-architecture` |
| `caching` | Cache Engineering | `caching` |
| `testing` | Test Strategy | `testing` |
| `observability` | Telemetry & Metrics | `observability` |
| `devops` | CI/CD & Delivery | `devops` |
| `production-readiness`| Operational Safety | `production-readiness` |
| `infrastructure-cost` | Infrastructure & Cost | `infrastructure-cost` |
| `documentation` | Technical Docs | `documentation` |
| `developer-experience`| DevEx & Tooling | `developer-experience` |
| `product-engineering`| Domain & Workflows | `product-engineering` |
| `frontend-engineering`| Frontend Systems | `frontend-engineering` |
| `ai-llm-engineering`  | AI/LLM Integration | `ai-llm-engineering` |
| `hiring-signals`      | Hiring & Craft Signals  | Dedicated isolated workflow running `hiring-signals` across the full repo context dump (triggered via `--hiring-signals` or `--profile hiring-signals`) |

### Multiple Profiles

You can specify `--profile` multiple times to run targeted multi-discipline reviews. ERB computes the deterministic union of the requested agents, ensures prerequisites run first, and executes each agent exactly once:

```bash
uv run erb review . --profile architecture --profile security --profile caching
```

### Skipping Individual Agents

Use `--skip` to exclude specific agents without changing your profile:

```bash
# Skip a single agent
uv run erb review . --skip devops

# Skip multiple agents (comma-separated or repeated flag)
uv run erb review . --skip devops,caching
uv run erb review . --skip devops --skip caching
```

### Agent Configuration (`agent_config.json`)

The `auto` profile is driven by a configurable JSON file. ERB resolves it using a **4-tier fallback hierarchy**:

1. `--agent-config <path>` — explicit CLI override
2. `<target-repo>/.erb/agent_config.json` — per-repository config (commit alongside your code)
3. `~/.erb/agent_config.json` — global user config (auto-created with defaults on first run)
4. Built-in Python defaults

The configuration file structure:

```json
{
  "version": 2,
  "always_include": [
    "repository-analyst", "architecture", "code-quality",
    "maintainability", "security", "dependency-security",
    "testing", "documentation", "developer-experience"
  ],
  "project_types": {
    "service": ["api-design", "performance", "scalability", "reliability",
                "distributed-systems", "data-architecture", "caching",
                "observability", "devops", "production-readiness",
                "infrastructure-cost", "product-engineering"],
    "cli":     ["performance", "reliability", "product-engineering"],
    "worker":  ["performance", "scalability", "reliability", "distributed-systems",
                "event-driven-systems", "data-architecture", "caching",
                "observability", "devops", "production-readiness",
                "infrastructure-cost", "product-engineering"],
    "frontend":["frontend-engineering", "performance", "reliability",
                "caching", "product-engineering"],
    "library": ["api-design", "performance", "reliability"],
    "tooling": ["performance", "reliability"],
    "unknown": ["performance", "reliability", "product-engineering"]
  },
  "conditional_signals": {
    "has_ci_or_infra":           ["devops", "infrastructure-cost"],
    "has_ai_llm":                ["ai-llm-engineering"],
    "has_database_or_data_layer":["data-architecture"],
    "has_event_messaging":       ["event-driven-systems"]
  },
  "exclude_agents": []
}
```

- **`always_include`** — agents that always run regardless of project type.
- **`project_types`** — additional agents added per detected application type (a repo may have multiple types).
- **`conditional_signals`** — additional agents triggered when specific infrastructure signals are detected (CI files, LLM frameworks, databases, event queues).
- **`exclude_agents`** — agents to unconditionally suppress (applied after all inclusions).

---

## Implemented Agents

ERB currently implements **25 review agents** registered in the default registry. Every specialist agent depends on and consumes the structured context generated by `repository-analyst`:

| Agent Name | Group | Dependencies | Focus Area |
| :--- | :--- | :--- | :--- |
| `repository-analyst` | `foundation` | *None* | Analyzes repository structure, files, entry points, and dependencies. |
| `architecture` | `architecture` | `repository-analyst` | High-level system design, boundaries, modularity, and cohesion. |
| `api-design` | `architecture` | `repository-analyst` | API contracts, REST conventions, error formats, and versioning. |
| `code-quality` | `quality` | `repository-analyst` | Code hygiene, antipatterns, error handling, and idiomatic practices. |
| `maintainability` | `quality` | `repository-analyst` | Technical debt, coupling, refactoring risks, and code complexity. |
| `performance` | `performance` | `repository-analyst` | Algorithmic efficiency, resource utilization, and runtime bottlenecks. |
| `scalability` | `performance` | `repository-analyst` | Concurrency, horizontal scaling boundaries, and resource contention. |
| `reliability` | `reliability` | `repository-analyst` | Fault tolerance, retry policies, circuit breakers, and timeouts. |
| `distributed-systems`| `reliability` | `repository-analyst` | Consensus, distributed state, consistency, and network partitions. |
| `event-driven-systems`| `reliability` | `repository-analyst` | Messaging semantics, event idempotency, backpressure, and schemas. |
| `data-architecture` | `data-architecture`| `repository-analyst` | Data modeling, migrations, query patterns, and integrity constraints. |
| `caching` | `caching` | `repository-analyst` | Invalidation strategies, cache stampede risks, and TTL correctness. |
| `security` | `security` | `repository-analyst` | Injection, authentication, authorization, and secret management. |
| `dependency-security`| `dependency-security`| `repository-analyst` | Supply-chain integrity, pinned dependencies, and vulnerability exposure. |
| `testing` | `testing` | `repository-analyst` | Test coverage, test pyramid balance, assertions, and test isolation. |
| `observability` | `observability` | `repository-analyst` | Structured logging, metrics instrumentation, tracing, and alerts. |
| `devops` | `devops` | `repository-analyst` | CI/CD pipelines, containerization, build reproducibility, and deployment. |
| `production-readiness`| `production-readiness`| `repository-analyst` | Health checks, graceful shutdown, environment isolation, and runbooks. |
| `infrastructure-cost`| `infrastructure-cost`| `repository-analyst` | Resource sizing, egress patterns, unconstrained compute, and cloud costs. |
| `documentation` | `documentation` | `repository-analyst` | README completeness, API documentation accuracy, and doc drift. |
| `developer-experience`| `developer-experience`| `repository-analyst` | Local setup friction, dev toolchains, linting, and feedback loops. |
| `product-engineering`| `product-engineering`| `repository-analyst` | Domain rules, workflow completeness, edge cases, and state machines. |
| `frontend-engineering`| `frontend-engineering`| `repository-analyst` | Component architecture, state management, bundle size, and web performance. |
| `ai-llm-engineering` | `ai-llm-engineering`| `repository-analyst` | Prompt injection, output validation, token usage, and model fallbacks. |
| `hiring-signals` | `hiring-signals` | `repository-analyst` | Engineering professionalism, code organization, and craft signals (dedicated workflow triggered via `--hiring-signals` or `--profile hiring-signals`). |

---

## Findings & Quality Gates

### Finding Model

Each synthesized finding contains:

- `id`: Consolidated unique finding identifier (e.g., `rel:1`, `sec:2`).
- `finding_ids`: List of source finding identifiers preserving agent provenance (e.g., `["reliability:1", "caching:2"]`).
- `title`: Concise description of the issue.
- `summary` / `description`: Detailed explanation of the architectural or implementation concern.
- `impact`: Concrete business or technical impact if left unaddressed.
- `recommendation`: Actionable guidance for remediation.
- `category`: Engineering category (e.g., `security`, `reliability`, `code-quality`).
- `severity`: Impact rating (`CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFO`).
- `confidence`: Calibrated score between `0.0` and `1.0` reflecting evidence strength.
- `priority`: Derived urgency (`P0`, `P1`, `P2`, `P3`).
- `evidence_ids` / `evidence`: Repository evidence keys and file references.

### Priority Derivation

Priorities are calculated deterministically by combining **Severity** (engineering impact) and **Confidence** (evidence clarity):

| Severity | Confidence $\ge 0.8$ | Confidence $0.5 \le c < 0.8$ | Confidence $< 0.5$ |
| :--- | :---: | :---: | :---: |
| **CRITICAL** | **P0** | **P1** | **P2** |
| **HIGH** | **P1** | **P2** | **P3** |
| **MEDIUM** | **P2** | **P3** | **P3** |
| **LOW** | **P3** | **P3** | **P3** |
| **INFO** | **P3** | **P3** | **P3** |

### Quality Gates (`--fail-on`)

The review policy evaluator evaluates final synthesized findings against the configured threshold.

| Threshold | Gate Fails On |
| :--- | :--- |
| `none` *(default)* | Review never fails (always exits with code `0`). |
| `info` | Findings with severity `INFO`, `LOW`, `MEDIUM`, `HIGH`, or `CRITICAL`. |
| `low` | Findings with severity `LOW`, `MEDIUM`, `HIGH`, or `CRITICAL`. |
| `medium` | Findings with severity `MEDIUM`, `HIGH`, or `CRITICAL`. |
| `high` | Findings with severity `HIGH` or `CRITICAL`. |
| `critical` | Findings with severity `CRITICAL` only. |

### Exit Code Contract

- **`0`**: Review completed successfully and quality gate passed.
- **`1`**: Review completed successfully, but one or more findings violated the `--fail-on` threshold.
- **`2`**: Invalid CLI options or configuration validation failure.
- **`130`**: Review cancelled by user (`SIGINT` / `Ctrl+C`).

---

## Progress and Cancellation

During execution, ERB displays live stage-by-stage progress via Rich terminal indicators:
- Plan resolution and agent discovery
- Current agent execution and elapsed timing
- Specialist review completion
- Deduplication and synthesis
- Quality gate policy evaluation

### Graceful Cancellation

If interrupted via `Ctrl+C` (`SIGINT`):
- Active spinners and live displays are immediately cleaned up.
- Active agent execution is marked as cancelled.
- The CLI terminates immediately with exit code `130`.
- No corrupt or partial JSON report is emitted.

---

## JSON Output Schema

When running with `--format json`, ERB outputs machine-readable JSON suitable for CI/CD integration:

```bash
uv run erb review . --format json
```

### Representative Output

```json
{
  "repository": "my-service",
  "summary": "The repository exhibits solid modular boundaries but lacks timeout policies on outbound HTTP calls.",
  "themes": [
    {
      "title": "Unbounded External Calls",
      "summary": "Multiple services make unmonitored external calls without timeout configurations.",
      "finding_ids": ["rel:1"]
    }
  ],
  "findings": [
    {
      "id": "rel:1",
      "finding_ids": ["reliability:1"],
      "title": "Missing HTTP client request timeouts",
      "summary": "Outbound HTTP requests in the payment integration client do not declare explicit timeouts.",
      "impact": "Slow third-party responses can exhaust thread pools and cascade failures.",
      "recommendation": "Configure explicit connect and read timeouts (e.g., 5 seconds) on all client instances.",
      "category": "reliability",
      "severity": "high",
      "confidence": 0.95,
      "priority": "p1",
      "evidence_ids": ["ev-pyproject", "ev-payment-client"],
      "evidence": ["src/clients/payment.py:45"]
    }
  ],
  "statistics": {
    "agents_executed": 25,
    "raw_findings": 42,
    "consolidated_findings": 14,
    "themes": 3,
    "total_tokens": 58420,
    "prompt_tokens": 46100,
    "completion_tokens": 12320
  },
  "policy": {
    "fail_on": "high",
    "matching_finding_ids": ["rel:1"],
    "passed": false
  },
  "duration_seconds": 18.42
}
```

---

## Interactive HTML Dashboards & Reports

ERB generates rich, self-contained, offline HTML dashboards stored in `~/.erb/reports/<project-name>/`:

- **Defect Review Dashboard (`report.html`, `style.css`, `main.js`)**: Focuses on triage, root-cause themes, severity prioritization, file grouping, consensus provenance, and delta diff comparison between historical evaluation runs.
- **Report Manifest (`manifest.json`)**: Automatically indexes all `<project>_report_<ddmmyyyy_hhmmss>.json` files newest-first.

To view or serve your dashboards locally at any time without re-running an LLM review:

```bash
# Open dashboard for the current project
erb dashboard .
# or by alias:
erb reports .

# Specify port or host
erb dashboard . --port 9000

# Refresh UI assets (report.html, main.js, style.css) to latest templates
erb dashboard . --refresh-ui
```

---

## Hiring Signals Assessment (`--hiring-signals`)

The **Hiring Signals Assessment** is completely separated from the standard defect review flow:

- **No Interactive Interruption**: Running `erb review .` focuses 100% on standard engineering defects and **never** asks interactively whether to include hiring signals.
- **Explicit Trigger**: To assess engineering craft, architectural maturity, and hiring signals, explicitly pass `--hiring-signals`:

```bash
# Run isolated full-repo hiring signals assessment on current repo:
erb review . --hiring-signals

# Or analyze another repository:
erb review /path/to/my-repo --hiring-signals
```

### 3-Step Execution Architecture

```text
┌─────────────────────────┐     ┌─────────────────────────────┐     ┌──────────────────────────────┐
│  Step 1: context.md     │ ──> │  Step 2: Token Chunker      │ ──> │  Step 3: Sequential Agent    │
│  Dump full repository   │     │  Split into <= 175k tokens  │     │  Adaptive Zero-Config Pacing │
│  (skip noise, summarize │     │  along file boundaries      │     │  Feed prior signals forward  │
│   massive lockfiles)    │     │                             │     │  Merge & deduplicate findings│
└─────────────────────────┘     └─────────────────────────────┘     └──────────────────────────────┘
```

1. **Step 1 — Full Repository Context Dump (`context.md`)**:
   - Walks the target codebase, skipping noise directories (`.git`, `node_modules`, `venv`, `__pycache__`, `.pytest_cache`, `.ruff_cache`, `htmlcov`, `reports`, `dist`, `build`, etc.) and binary files.
   - Summarizes massive dependency lockfiles (`uv.lock`, `package-lock.json`, `Cargo.lock`, `poetry.lock`, etc.) with line/byte metadata and a 30-line excerpt, proving lockfile discipline without blowing token quotas.
   - Deterministically registers `ev-...` evidence IDs for every included file so all code citations resolve cleanly.
2. **Step 2 — Token Estimation & Safe Chunking**:
   - Estimates token count ($\approx 4\text{ chars/token}$ BPE ratio).
   - Partitions the repository into chunks of at most **175,000 tokens** along file boundaries, safely under Gemini's 250,000 TPM limit.
3. **Step 3 — Sequential Analysis with Adaptive Rate Pacing (`AdaptiveRatePacer`)**:
   - The single `HiringSignalAgent` (`hiring-signals`) analyzes each chunk sequentially.
   - **Zero-Config Dynamic Pacing**:
     - **Paid API Keys**: Starts optimistically with **0s artificial delay** back-to-back across all chunks.
     - **Free Tier Keys**: If rate limits occur or are discovered, dynamically paces requests based on a rolling 60s sliding window and discovered quota limits from Gemini API metadata.
   - Passes previously identified signal summaries forward to subsequent chunks to avoid duplicate findings.
   - Merges findings and summaries across all chunks into a unified dossier.

### Dedicated Report Artifacts (`~/.erb/reports/<project-name>/`)

When running `--hiring-signals`, ERB writes dedicated files separate from the defect review files:

| Artifact | File Name | Description |
| :--- | :--- | :--- |
| **JSON Report** | `<project>_hiring-signals_report_<ddmmyyyy_hhmmss>.json` | Structured JSON containing executive summaries, perspective lenses, and categorized signals. |
| **Hiring UI** | `hiring-signals-report.html` | Stakeholder-friendly executive dashboard (100% offline, zero CDN). |
| **UI Logic** | `portfolio.js` | Client-side search, filtering, and cross-run synthesis engine. |
| **UI Styles** | `portfolio.css` | Light/Dark theme styles and print layout rules. |
| **Hiring Signals Manifest** | `hiring-signals_manifest.json` | Index of all historical hiring signals evaluation runs sorted newest-first (kept separate from standard `manifest.json`). |

### Stakeholder Dashboard Features

Open the dedicated hiring signals dashboard directly at any time:

```bash
erb dashboard . --hiring-signals
# or
erb reports . --hiring-signals
```

- **Dual View Modes**:
  - **Individual Report View**: Inspect any historical run via the report selector dropdown.
  - **Consolidated (All Reports) View**: Fetches all runs listed in `hiring-signals_manifest.json`, merges signals, tracks occurrence counts across runs, and displays **"Verified in X / Y reports"** badges.
- **Hero Scorecard & 4 KPI Cards**: Clickable filters for *Demonstrated Strengths* (emerald), *Potential Signals* (cyan/indigo), *Actionable Polish Gaps* (amber/rose), and *Unknowns* (slate).
- **3 Stakeholder Perspective Lenses**:
  - 🎯 **Executive Brief**: High-level synthesis of candidate engineering maturity.
  - 🤝 **Recruiter & Hiring Manager Lens**: Non-technical summary of project purpose, documentation clarity, and work-sample readiness.
  - ⚙️ **Senior Engineer & Architect Lens**: Technical deep-dive into modularity, testing discipline, error handling, and reliability.
- **18-Category Dimension Matrix**: Interactive chips for *Architecture*, *Engineering Craft*, *Testing Discipline*, *CI/CD*, *Developer Experience*, *Reliability*, *Security*, etc.
- **Export Capabilities**:
  - **Copy Hiring Dossier (Markdown)**: Generates clean markdown formatted for recruitment panels and interview loops.
  - **Export as PDF**: Print-ready formatting with code evidence expanded.

#### Refreshing the Reports Dropdown (`hiring-signals_manifest.json`)

To regenerate and update the dropdown list in `hiring-signals_manifest.json` after manually adding a report file, run:

```bash
uv run erb dashboard <repository-or-project-name> --hiring-signals --refresh-ui
# or via:
uv run erb reports <repository-or-project-name> --hiring-signals --refresh-ui
```

**What this does**:
- **Re-scans** your project directory (`~/.erb/reports/<project_name>/`) for all files matching `<project>_hiring-signals_report_<ddmmyyyy_hhmmss>.json`.
- **Re-builds `hiring-signals_manifest.json`** sorted chronologically with the newest report as `latest`.
- **Refreshes the UI assets** (`hiring-signals-report.html`, `portfolio.js`, `portfolio.css`) and opens the dashboard with the updated dropdown.

> [!TIP]
> **Alternative (Automatic Dynamic Scan)**:
> If your dashboard server is already running, you can simply delete `hiring-signals_manifest.json`:
> ```bash
> rm ~/.erb/reports/<project_name>/hiring-signals_manifest.json
> ```
> The server's `/api/hiring-signals-reports` endpoint automatically re-scans the directory dynamically on your next browser refresh.

---

## CI/CD Integration

Use ERB in continuous integration workflows as an automated quality gate:

### GitHub Actions Example

```yaml
name: Engineering Review Gate

on:
  pull_request:
    branches: [ main ]

jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Install uv
        uses: astral-sh/setup-uv@v3
        with:
          version: "latest"

      - name: Set up Python
        run: uv python install 3.13

      - name: Install dependencies
        run: uv sync

      - name: Run Engineering Review Gate
        env:
          ERB_GEMINI_API_KEY: ${{ secrets.ERB_GEMINI_API_KEY }}
        run: |
          uv run erb review . \
            --profile quality \
            --fail-on high \
            --format json \
            -o erb-report.json

      - name: Upload Review Artifact
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: engineering-review-report
          path: erb-report.json
```

---

## Configuration & Environment Variables

ERB is configured via CLI arguments and environment variables (loaded automatically from `.env` via `python-dotenv`):

| Variable | Description | Default |
| :--- | :--- | :--- |
| `ERB_GEMINI_API_KEY` | API key for Google Gemini inference. | *None* |
| `ERB_GEMINI_MODEL` | Model override for Google Gemini. | `gemini-3.1-flash-lite` |
| `ERB_LLM_MODEL` | Fallback model name for Google Gemini. | *None* |
| `ERB_LLM_TIMEOUT_SECONDS` | Maximum timeout in seconds per provider request. | `60.0` (Gemini, OpenRouter), `300.0` (Ollama) |
| `ERB_LLM_MAX_RETRIES` | Maximum retry attempts for failed provider requests. | `2` |
| `ERB_OPENROUTER_API_KEY` | API key for OpenRouter inference. | *None* |
| `ERB_OPENROUTER_MODEL` | Model override for OpenRouter. | `google/gemini-2.5-flash` |
| `ERB_OPENROUTER_BASE_URL` | Base API URL for OpenRouter. | `https://openrouter.ai/api/v1` |
| `ERB_OLLAMA_MODEL` | Model override for local Ollama. | `qwen3.5:9b` |
| `ERB_OLLAMA_BASE_URL` | Base API URL for local Ollama service. | `http://localhost:11434` |
| `ERB_OLLAMA_REASONING_EFFORT` | Optional reasoning effort for Ollama (e.g., `none`, `low`, `medium`, `high`). | *None* |

---

## Repository Architecture & Application Context

### Application context

Application context is derived from repository evidence and describes the types of software present in the repository.

A repository may have multiple application types.

The detector is deterministic and does not use an LLM.

#### Supported Application Types:
- `cli`: Command-line tools and utilities (e.g. entrypoints in `pyproject.toml` `[project.scripts]`, `package.json` `bin`, or CLI interfaces).
- `service`: Long-running HTTP/network services and APIs (e.g. FastAPI, Express, Spring Boot, HTTP routing and server listen handlers).
- `worker`: Background task runners and event/queue consumers (e.g. Celery, Kafka consumers, queue loops).
- `library`: Reusable packages intended for import without application startup (e.g. package manifests without application entrypoints).
- `frontend`: Browser and client applications (e.g. React, Vue, Svelte, UI components, frontend build scripts).
- `tooling`: Developer tooling, code generators, linters, analyzers, and evaluation harnesses.
- `unknown`: Insufficient positive evidence to determine application type.

> `unknown` means insufficient positive evidence, not an inferred application type.

---

## Project Structure


```text
engineering-review-board/
├── src/erb/
│   ├── agents/               # 25 review agents, registry, runner
│   │   ├── repository_analyst/
│   │   ├── architecture/
│   │   ├── security/
│   │   ├── code_quality/
│   │   └── ...
│   ├── cli.py                # Typer CLI entrypoint and commands
│   ├── context/              # Context assembly for agent execution
│   ├── core/                 # Findings, priorities, severities, agent contracts
│   ├── evidence/             # Evidence selector and models
│   ├── llm/                  # Providers (Gemini, OpenRouter, Ollama) and factories
│   ├── policy/               # Quality gates, thresholds, and policy evaluation
│   ├── progress/             # Rich live terminal progress reporting
│   ├── reporting/            # Terminal and JSON formatters, report models
│   ├── repository/           # Static repository analysis and intelligence
│   ├── review/               # ReviewConfig, ReviewRunner, profiles, AgentConfig, auto-selection
│   └── synthesis/            # Multi-agent synthesis, deduplication, and themes
├── tests/                    # 800+ automated unit, regression, and CLI tests
├── pyproject.toml            # Project specification, dependencies, tool configurations
└── README.md                 # Primary documentation
```

---

## Development & Testing

### Running Tests

Execute the automated test suite with `pytest`:

```bash
uv run pytest -q
```

Run tests with test coverage:

```bash
uv run pytest --cov=erb
```

### Code Formatting & Linting

ERB enforces strict code formatting and linting via `ruff`:

```bash
uv run ruff check .
uv run ruff format --check .
```

To automatically format and fix lint issues:

```bash
uv run ruff format .
uv run ruff check --fix .
```

---

## Roadmap

### Completed Milestones
- [x] Static repository intelligence & evidence selection
- [x] LLM provider abstraction (Gemini, OpenRouter, Ollama)
- [x] 25 Specialized engineering review agents
- [x] Topological dependency-first agent execution graph
- [x] Multi-agent finding synthesis and cross-cutting themes
- [x] Objective finding priority derivation (`P0`–`P3`)
- [x] Live Rich terminal review progress and cancellation (`Ctrl+C` / exit code 130)
- [x] Standardized dual reporting (Terminal & JSON)
- [x] Deterministic review policy quality gates (`--fail-on`)
- [x] Multi-profile resolution and filtering
- [x] Formalized review configuration contract (`ReviewConfig`)
- [x] Context-aware `auto` profile — project-type detection, conditional signals, `always_include`
- [x] Configurable `agent_config.json` with 4-tier fallback hierarchy (CLI → repo → user global → built-in)
- [x] `--skip` flag for runtime agent exclusion without profile changes
- [x] Auto-creation of `~/.erb/agent_config.json` with defaults on first run

### Next Directions
- Incremental review caching for large repositories
- GitHub Pull Request automated comment integration