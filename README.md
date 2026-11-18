# ERBoard - Engineering Review Board

AI-powered multi-agent engineering review system for evaluating software repositories across production engineering disciplines.

---

## Overview

**ERBoard (Engineering Review Board)** is an automated engineering review framework. Rather than acting as a simple code wrapper or generic prompt assistant, ERB uses specialized review agents—each focused on a specific engineering discipline—operating on static repository intelligence and structured code evidence.

Specialist findings are consolidated and synthesized by a dedicated synthesis agent to eliminate duplicates, identify cross-cutting architectural themes, and derive actionable priorities. The resulting findings can then be evaluated against deterministic quality gates (`--fail-on`) to enforce engineering standards in local development and continuous integration.

```mermaid
flowchart TD
    subgraph Input["Repository & Input"]
        Repo["Target Repository"]
        Config["Configuration & Signals\n(~/.erboard, .env, agent_config.json)"]
    end

    subgraph StaticAnalysis["Static Repository Intelligence"]
        Analyzer["RepositoryAnalyzer\n(Languages, Frameworks, Context)"]
        Selector["EvidenceSelector\n(Targeted File & Manifest Slices)"]
    end

    subgraph Orchestration["Review Orchestration Engine"]
        Profile["Profile Resolver\n(auto, full, quality, domain)"]
        Scheduler["Dependency Resolver\n(Topological Agent Ordering)"]
        Runner["AgentRunner & Checkpoint Manager"]
    end

    subgraph Agents["Specialist Review Agents"]
        Foundation["repository-analyst\n(Foundation Context)"]
        DefectAgents["24 Defect Specialist Agents\n(Architecture, Security, Reliability, etc.)"]
        LLM["LLM Provider Abstraction\n(Gemini, Vertex AI, OpenRouter, Ollama)"]
    end

    subgraph SynthesisLayer["Consolidation & Quality Gate"]
        Synthesizer["ReviewSynthesisAgent\n(Deduplication & Cross-Cutting Themes)"]
        Priority["Priority Derivation\n(P0 - P3 Urgency)"]
        Policy["ReviewPolicyEvaluator\n(--fail-on Quality Gate)"]
    end

    subgraph Outputs["Reporting & Dashboards"]
        TerminalUI["Rich Terminal Display"]
        JsonReport["Machine-Readable JSON"]
        Dashboard["Interactive HTML Dashboard\n(Offline, Delta Diff, Triage, PDF)"]
    end

    Repo --> Analyzer
    Config --> Profile
    Analyzer --> Selector
    Analyzer --> Profile
    Selector --> Foundation
    Profile --> Scheduler
    Scheduler --> Runner
    Runner --> Foundation
    Foundation --> DefectAgents
    DefectAgents <--> LLM
    DefectAgents --> Synthesizer
    Synthesizer --> Priority
    Priority --> Policy
    Policy --> TerminalUI
    Policy --> JsonReport
    Policy --> Dashboard
```

> For comprehensive execution flows and sequence diagrams, see the [Documentation Index](docs/README.md):
> - [Custom Multi-Agent Orchestration & Agentic Design](docs/agentic-architecture.md)
> - [System Flow Diagram](docs/diagrams/system-flow.md)
> - [Review Sequence Diagram](docs/diagrams/review-sequence.md)

---

## Key Features

- **25 Implemented Review Agents**: Dedicated agents across architecture, reliability, performance, security, data, DevOps, and code quality.
- **Context-Aware Auto Profile**: Default `--profile auto` detects project type (service, CLI, worker, frontend, library, …) and selects only the relevant agents, eliminating noise and reducing token costs.
- **Configurable Agent Selection**: `~/.erboard/agent_config.json` (auto-created on first run) defines which agents run per project type and under which signals (CI/infra, AI/LLM, database, event-messaging). Supports a 4-tier fallback hierarchy: CLI override → target-repo config → user global config → built-in defaults.
- **Dependency-First Execution**: Automatic topological ordering of agents ensures foundation analysis precedes specialist evaluation.
- **Profile-Aware Execution**: Target specific engineering concerns (`--profile security`, `--profile quality`) or run all 24 Engineering Defect Review agents (1 foundation `repository-analyst` + 23 defect specialists) via `--profile full`, while `--hiring-signals` runs the dedicated full-repository Hiring Signals workflow.
- **Multi-Profile Support**: Combine multiple profiles with automatic agent deduplication and unified reporting.
- **Agent Skip**: Exclude individual agents at runtime with `--skip <name>` without changing your profile.
- **Evidence-Based Findings**: Findings are grounded in repository evidence keys, paths, and content slices.
- **Finding Synthesis**: Deduplicates overlapping specialist findings across agents and preserves provenance (`finding_ids`) using the review synthesis agent.
- **Objective Priority Derivation**: Deterministically calculates finding priorities (`P0` through `P3`) based on severity and evidence confidence.
- **CI/CD Quality Gates**: Configurable failure thresholds (`--fail-on <severity>`) with deterministic exit codes.
- **Multiple Providers**: Built-in support for Google Gemini, OpenRouter, and local/cloud Ollama inference.
- **Live Progress & Clean Cancellation**: Real-time terminal progress indicators with graceful `Ctrl+C` cancellation and terminal restoration.
- **Unified Reporting**: Dual-mode reporting with identical review models across Rich terminal output and structured JSON.

---

## Tech Stack

- **Runtime & Language**: Python `>= 3.13` (strict typing, modern standard library features)
- **CLI & Formatting**: [Typer](https://typer.tiangolo.com/) with [Rich](https://github.com/Textualize/rich) terminal styling and live progress indicators
- **Data Validation & Schemas**: [Pydantic v2](https://docs.pydantic.dev/latest/) for models, telemetry, and configuration contracts
- **LLM Integration**: Google GenAI SDK (`google-genai`), OpenAI SDK (`openai`), and Ollama REST client
- **Package & Dependency Management**: [uv](https://docs.astral.sh/uv/) and standard PEP 621 metadata
- **Quality & Testing**: [pytest](https://docs.pytest.org/), [pytest-cov](https://pytest-cov.readthedocs.io/), and [Ruff](https://docs.astral.sh/ruff/) (linter & code formatter)

---

## Installation

ERB can be installed globally as a standalone CLI tool or set up locally for development.

### Prerequisites

Before installing ERB, ensure your environment meets the following requirements:

- **Operating System**: Linux (x86_64, aarch64), macOS (Intel, Apple Silicon), or native Windows (PowerShell 5.1+ / PowerShell 7+, or via WSL).
- **Python**: Version `3.13` or newer (required by core dependencies and typing constructs).
- **Package Manager (Optional but recommended)**: [`uv`](https://docs.astral.sh/uv/) or [`pipx`](https://pipx.pypa.io/) for isolated standalone tool installation.
- **LLM Access**:
  - Cloud: Google Gemini API key (`ERB_GEMINI_API_KEY`) or OpenRouter API key (`ERB_OPENROUTER_API_KEY`).
  - Local: [Ollama](https://ollama.ai/) running locally (`http://localhost:11434`) with supported models (e.g., `qwen3.5:9b`).

> [!IMPORTANT]
> ERB strictly requires **Python 3.13 or newer**. Standalone tool installations via `uv tool` or `pipx` must be configured with a Python 3.13+ runtime (e.g., `uv python install 3.13`).

### Option A: One-Line Installer (Recommended)

#### Linux, macOS, or WSL

Install ERB globally with a single command:

```bash
curl -fsSL https://raw.githubusercontent.com/kalandkar/erboard/main/install.sh | bash
```

The installer automatically detects `uv`, `pipx`, or standard Python `>= 3.13`, installs the standalone executable to `~/.local/bin/erboard`, and prompts to configure your credentials.

#### Native Windows (PowerShell 5.1+ / PowerShell 7+)

Install ERB globally on native Windows from PowerShell:

```powershell
irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1 | iex
```

To pass options through the one-liner installer:

```powershell
# Skip interactive setup prompt
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1))) -NoSetup

# Automatically install uv if missing
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1))) -InstallUv -NoSetup
```

Supported installer parameters:
- `-Editable`: Install from local cloned repository in editable mode (`uv tool install --editable`).
- `-InstallUv`: Automatically install `uv` if missing, without interactive confirmation.
- `-NoSetup`: Skip the interactive `erboard setup` credential configuration prompt.
- `-NoCompletion`: Skip shell autocompletion configuration.
- `-Help`: Show usage instructions.

#### Windows Notes

- **PATH Persistence**: `install.ps1` appends the tool directory (`uv tool dir --bin` or `%USERPROFILE%\.local\bin`) to your User PATH in the registry. Restart your terminal or open a new PowerShell session for PATH changes to take effect.
- **Execution Policy**: Running `irm ... | iex` streams code directly into the current session and is not blocked by Windows PowerShell Execution Policy (`Restricted` or `RemoteSigned`).
- **Git Requirement**: Installing directly from GitHub via `uv tool` or `pipx` requires `git` on PATH. If Git is not installed, install [Git for Windows](https://git-scm.com/download/win) or run `winget install --id Git.Git -e --source winget`.
- **Shell Autocompletion**: Native PowerShell Tab completion is not yet supported. If Git Bash is present, `install.ps1` configures autocomplete in `%USERPROFILE%\.bashrc`.

### Option B: Global Install via `uv tool` or `pipx`

```bash
# Using uv (fastest)
uv tool install erboard

# Or directly from GitHub
uv tool install git+https://github.com/kalandkar/erboard.git

# Using pipx
pipx install erboard
```

### Option C: Run Without Installing (`uvx`)

Try ERBoard with nothing installed permanently. [`uv`](https://docs.astral.sh/uv/) downloads it into a temporary cached environment and runs it across **Linux**, **macOS**, and **Windows**.

```bash
# Run the latest version directly from GitHub (Linux, macOS, and Windows)
uvx --from git+https://github.com/kalandkar/erboard.git erboard review .

# Pin a specific branch, tag, or commit
uvx --from git+https://github.com/kalandkar/erboard.git@v0.1.0 erboard review .
```

`--from git+https://github.com/kalandkar/erboard.git` instructs `uvx` to fetch and run `erboard` directly from the GitHub repository without requiring a prior local clone or global install.

Providing credentials: `erboard setup` saves your settings permanently to `~/.erboard/.env`, so for a one-time run you can pass your API key inline as an environment variable instead:

#### Linux, macOS, or WSL (Bash / Zsh)

```bash
ERB_GEMINI_API_KEY="your_key" \
uvx --from git+https://github.com/kalandkar/erboard.git erboard review .
```

#### Native Windows (PowerShell)

```powershell
$env:ERB_GEMINI_API_KEY="your_key"; uvx --from git+https://github.com/kalandkar/erboard.git erboard review .
```

You can also keep your keys in `~/.erboard/.env` (`%USERPROFILE%\.erboard\.env` on Windows) or in the target repo's `.erboard/.env` / `.env` (see [Configuration](#configuration--layered-environment-resolution)). They will be picked up automatically.

#### Notes

- Requires Python `>= 3.13`. `uv` will fetch a suitable Python automatically if you don't have one.
- The first run is slower while dependencies download. Later runs reuse the cache.
- Reports are written to the target repository (with `-o`) or `~/.erboard/reports/`, so they remain after the temporary environment is gone.
- To keep `erboard` permanently, use [Option A](#option-a-one-line-installer-recommended) or [Option B](#option-b-global-install-via-uv-tool-or-pipx).

### Option D: Local Repository Setup (Development)

```bash
git clone https://github.com/kalandkar/erboard.git
cd erboard
uv sync
```

To link your local development build globally to `~/.local/bin/erboard` in **editable mode** (so any changes you make in this repository take effect immediately everywhere in your shell):

```bash
# Install / link locally in editable mode
uv tool install --reinstall --editable .
```

You can now run `erboard` globally anywhere on your system:

```bash
cd /path/to/any-repo
erboard review .
```

### Uninstallation

To cleanly remove ERB from your system:

> [!CAUTION]
> Running `./uninstall.sh --purge` or `uninstall.ps1 -Purge` permanently deletes `~/.erboard`, removing all saved LLM provider API credentials, custom `agent_config.json` files, and historical HTML/JSON review reports.

#### Linux, macOS, or WSL

```bash
# One-line uninstaller (handles uv tool, pipx, standalone venv, and binary cleanup)
curl -fsSL https://raw.githubusercontent.com/kalandkar/erboard/main/uninstall.sh | bash

# From cloned repository
./uninstall.sh

# Complete wipe (removes binary + ~/.erboard credentials, config, and reports)
./uninstall.sh --purge
```

#### Native Windows (PowerShell 5.1+ / PowerShell 7+)

```powershell
# Interactive uninstaller (prompts before removing credentials or reports)
irm https://raw.githubusercontent.com/kalandkar/erboard/main/uninstall.ps1 | iex

# Non-interactive uninstall, keeping ~/.erboard configuration and reports
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalandkar/erboard/main/uninstall.ps1))) -KeepData

# Complete wipe (removes binary + permanently deletes %USERPROFILE%\.erboard)
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kalandkar/erboard/main/uninstall.ps1))) -Purge

# From cloned repository
.\uninstall.ps1 -Purge
```

```bash
# Or using package managers directly
uv tool uninstall erboard
# or: pipx uninstall erboard
```

---

## Configuration & Layered Environment Resolution

ERB resolves configuration with a 3-tier precedence hierarchy:

```text
1. Shell Process Environment (Highest priority: export ERB_GEMINI_API_KEY=...)
       ↓
2. Target Repository .env (<target-repo>/.erboard/.env or <target-repo>/.env)
       ↓
3. Global User Configuration (~/.erboard/.env, configured via 'erboard setup')
```

### Interactive Setup (`erboard setup`)

Run the interactive setup wizard to configure your default LLM provider, API keys, and models. Settings are saved to `~/.erboard/.env`:

```bash
erboard setup
```

#### Non-Interactive Setup for Scripts & CI/CD

Configure any provider non-interactively in automated CI/CD pipelines, container entrypoints, or headless developer environments using `--non-interactive`:

```bash
# 1. Google Gemini (Google AI Studio)
erboard setup --provider gemini --api-key "$GEMINI_API_KEY" --non-interactive

# 2. Google Cloud Vertex AI (Mode A - ADC / IAM with GCP Project & Location)
erboard setup --provider vertex-ai --vertex-project "$GOOGLE_CLOUD_PROJECT" --vertex-location global --non-interactive

# 3. Google Cloud Vertex AI (Mode B - Vertex AI Express API Key)
erboard setup --provider vertex-ai --api-key "$VERTEX_API_KEY" --non-interactive

# 4. OpenRouter (Multi-Provider Cloud Inference)
erboard setup --provider openrouter --api-key "$OPENROUTER_API_KEY" --model "anthropic/claude-3.5-sonnet" --non-interactive

# 5. Ollama (Local / Offline Inference)
erboard setup --provider ollama --model "qwen3.5:9b" --non-interactive
# Note: To direct Ollama to an external or LAN server, set ERB_OLLAMA_BASE_URL:
# export ERB_OLLAMA_BASE_URL="http://ollama-server.internal:11434"
```

---

## Quick Start

Once installed globally, you can run `erboard` from any directory without `uv run`:

1. **Configure credentials** (if you haven't already):

   ```bash
   erboard setup
   # Or export in your shell:
   export ERB_GEMINI_API_KEY="your-gemini-api-key"
   ```

2. **Run a review on any repository or directory**:

   ```bash
   # From within the target repository:
   erboard review .
   # Or review any specific path:
   erboard review /path/to/my-project
   ```

3. **Run a focused quality review**:

   ```bash
   erboard review . --profile quality
   ```

4. **Run a security review with CI quality gates**:

   ```bash
   erboard review . --profile security --fail-on high
   ```

---

## CLI Usage

The ERB CLI entry point is `erboard` (run with `uv run erboard` or installed directly).

### Commands

| Command | Arguments | Description |
| :--- | :--- | :--- |
| `erboard review` | `<repository>` | Execute an AI engineering review on the target directory. |
| `erboard dashboard` | `[repository_or_project]` | Open or serve local HTML dashboard (`report.html` by default, or `hiring-signals-report.html` with `--hiring-signals`). Omit target to choose interactively, pass `--refresh-ui` to rebuild UI templates without LLM calls, or pass `--all` to refresh all projects. |
| `erboard reports` | `[repository_or_project]` | Alias for `erboard dashboard` — view, serve, or refresh historical evaluation reports (`--hiring-signals`, `--refresh-ui`, `--all`). |
| `erboard analyze` | `<repository>` | Perform static repository analysis and output structure intelligence as JSON (supports `-o` / `--output <file>`). |
| `erboard evidence` | `<repository>` | Extract and display structured repository evidence items as JSON (supports `-o` / `--output <file>`). |
| `erboard setup` | *None* | Interactive first-time setup for LLM provider API keys and default models. |
| `erboard models` | `[--refresh] [--gemini] [--vertex-ai] [--openrouter] [--zdr] [--ollama]` | List recommended and cached LLM models or refresh provider catalogs (`~/.erboard/completions/`). |
| `erboard completion` | `[install\|show\|uninstall]` | Install, display, or manage terminal autocomplete scripts (bash, zsh, fish). |
| `erboard hello` | *None* | Verify CLI availability and configuration. |
| `erboard version` | *None* | Display the installed ERB version. |

---

### Terminal Autocomplete (<Space> & <Tab>)

ERB includes a zero-latency terminal autocomplete experience for `bash`, `zsh`, and `fish` triggered on `<Space>` and `<Tab>`, featuring a highlight theme and commands ordered by practical relevance:

```text
$ erboard █
┌──────────────────────────────────────────────────────────────────────────┐
│ ▸ review      Execute an AI engineering review on the target directory   │ ← Highlighted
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
erboard completion install

# Install for a specific shell
erboard completion install bash
erboard completion install zsh
erboard completion install fish

# Display completion script to stdout
erboard completion show zsh

# Uninstall completions and remove shell hooks
erboard completion uninstall
```

---

### `erboard review` Options

```bash
uv run erboard review [OPTIONS] {repository}
```

| Option | Flag(s) | Allowed Values | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| **Profile** | `--profile` | `auto`, `full`, `quality`, or domain profile (accepts comma-separated list or repeatable flag) | `auto` | Review profile(s) to execute. `auto` selects agents based on repository context. `full` runs all 24 defect specialist agents. |
| **Hiring Signals** | `--hiring-signals` | *Flag* | *Disabled by default* | Run the isolated full-repository Hiring Signals assessment workflow (generates `context.md`, chunked analysis, and opens `hiring-signals-report.html`). |
| **Skip Agents** | `--skip` | Agent name(s) | *None* | Skip individual agents. Accepts a comma-separated list or repeatable flag (e.g., `--skip devops --skip caching`). |
| **Agent Config** | `--agent-config` | File path | *See hierarchy* | Path to a custom `agent_config.json`. Overrides the automatic config lookup hierarchy. |
| **Quality Gate** | `--fail-on` | `none`, `info`, `low`, `medium`, `high`, `critical` | `none` | Fail with exit code 1 when findings meet or exceed this severity. |
| **Format** | `--format`, `--output-format` | `terminal`, `json`, `text` | `terminal` | Output report format. |
| **Output File** | `--output`, `-o` | File path | *stdout* | Write report to file instead of standard output. |
| **Provider** | `--gemini` | *Flag* | *Default* | Use Google Gemini provider. |
| | `--vertex-ai`, `--vertex` | *Flag* | *False* | Use Google Cloud Vertex AI enterprise provider. |
| | `--openrouter` | *Flag* | *False* | Use OpenRouter provider. |
| | `--zdr` | *Flag* | *False* | Enforce OpenRouter Zero Data Retention (`provider.zdr: true`) per request (`--openrouter` only; also honors `ERB_OPENROUTER_ZDR=1`). |
| | `--ollama` | *Flag* | *False* | Use local Ollama provider. |
| **Vertex Options** | `--vertex-project` | GCP project ID | *None* | Google Cloud Project ID for Vertex AI (ADC authentication). |
| | `--vertex-location` | Region slug | `global` | Vertex AI regional endpoint (e.g., `global`, `us-central1`, `eu`). |
| **Model** | `--model` | String | *Provider default* | Override the default LLM model name. |
| **Serve Dashboard** | `--serve`, `--open` / `--no-serve`, `--no-open` | *Flag* | *Interactive terminal* | Serve the HTML dashboard locally via HTTP and open in the default browser. |
| **Refresh UI** | `--refresh-ui` | *Flag* | `False` | Run LLM review and overwrite dashboard UI templates (`report.html`, `style.css`, `main.js`, `docs.json`) with latest packaged versions. |
| **Resume Checkpoint**| `--resume` / `--no-resume` | *Flag* | `True` | Resume review from a previous checkpoint if available. |
| **Fresh Start** | `--fresh` | *Flag* | `False` | Discard existing checkpoint and start a completely fresh review. |
| **Fail Fast** | `--fail-fast` | *Flag* | `False` | Abort review immediately if any specialist agent fails. |
| **Debug** | `--debug` | *Flag* | `False` | Emit diagnostics (provider timing, retry events, Ollama thinking trace) to stderr. |
| **Skip Confirmation** | `-y`, `--yes`, `--no-confirmation` | *Flag* | `False` | Skip interactive data privacy confirmation prompt before sending code (also honors `ERB_NO_CONFIRMATION=1`). |

*(Note: Provider flags, `--model`, `--debug`, and `-y`/`--yes`/`--no-confirmation` can also be specified before the subcommand, e.g., `erboard -y --debug review .`)*

---

## LLM Providers

ERB includes a configuration-driven provider layer supporting cloud and local inference:

| Provider | CLI Selection | Default Model | Required API Key | Optional Environment Variables |
| :--- | :--- | :--- | :--- | :--- |
| **Google Gemini** | `--gemini` *(default)* | `gemini-3.5-flash-lite` | `ERB_GEMINI_API_KEY` | `ERB_GEMINI_MODEL`, `ERB_LLM_MODEL` |
| **Google Cloud Vertex AI** | `--vertex-ai`, `--vertex` | `gemini-3.5-flash-lite` | *None (ADC / IAM)* or `ERB_VERTEX_API_KEY` | `ERB_VERTEX_PROJECT`, `ERB_VERTEX_LOCATION`, `ERB_VERTEX_API_KEY`, `~/.erboard/vertex_locations.json` |
| **OpenRouter** | `--openrouter` | `cohere/north-mini-code:free` | `ERB_OPENROUTER_API_KEY` | `ERB_OPENROUTER_MODEL`, `ERB_OPENROUTER_BASE_URL`, `ERB_OPENROUTER_ZDR` |
| **Ollama** | `--ollama` | `qwen3.5:9b` (local), `gemma4:31b-cloud` (cloud) | *None (Local or signed-in `ollama signin`)* | `ERB_OLLAMA_MODEL`, `ERB_OLLAMA_BASE_URL` |

### Ready-to-Use Provider Command Recipes & Cheatsheet

ERB supports direct inline execution one-liners, persistent shell environment configurations, and task-oriented workflow combinations.

#### 1. Google Gemini (Google AI Studio)
- **Default Model**: `gemini-3.5-flash-lite`
- **Authentication**: `ERB_GEMINI_API_KEY` or `GEMINI_API_KEY` (from [Google AI Studio](https://aistudio.google.com/apikey))

```bash
# Self-contained one-liner with model override:
ERB_GEMINI_API_KEY="AIza..." erboard review . --model gemini-2.5-pro

# Shell environment workflow:
export ERB_GEMINI_API_KEY="your-api-key"
erboard review .
```

#### 2. Google Cloud Vertex AI (`--vertex-ai` / `--vertex`)
- **Default Model**: `gemini-3.5-flash-lite`
- **Default Location**: `global` (supported by `~/.erboard/vertex_locations.json`)
- **Authentication**: Dual Auth Modes (IAM / ADC Mode A or Express API Key Mode B)

```bash
# Mode A: Enterprise ADC / IAM (Project Mode with IAM / ADC Credentials)
gcloud auth application-default login
erboard review . --vertex-ai --vertex-project "your-gcp-project-id" --vertex-location global

# Mode A via Shell Environment:
export ERB_VERTEX_PROJECT="your-gcp-project-id"
export ERB_VERTEX_LOCATION="us-central1"
erboard review . --vertex-ai

# Mode B: Vertex AI Express Mode (API Key without GCP Project ID)
ERB_VERTEX_API_KEY="AQ..." erboard review . --vertex-ai

# Flag precedence: When both --gemini and --vertex-ai are supplied, Vertex AI takes precedence:
erboard review . --gemini --vertex-ai --vertex-project "your-gcp-project-id"
```

> [!IMPORTANT]
> **Vertex AI Dual Auth Modes are Mutually Exclusive:**
> - **Mode A (Enterprise ADC / IAM)**: Activated when a GCP project ID is supplied (`--vertex-project`, `ERB_VERTEX_PROJECT`, or `GOOGLE_CLOUD_PROJECT`). In this mode, ERB uses `gcloud auth application-default login` or service account credentials and strictly sets `api_key=None`.
> - **Mode B (Express API Key Mode)**: Activated when `ERB_VERTEX_API_KEY` is provided without a GCP project ID.
> Supplying both an API key and a project ID simultaneously will raise an SDK configuration conflict.

> [!TIP]
> - **Terminal Autocomplete**: Press `<Tab>` or `<Space>` on `--vertex-location` to dynamically search and select from all 23 global regions loaded from `~/.erboard/vertex_locations.json`.

##### Configuring Zero Data Retention (ZDR) on Vertex AI

> [!NOTE]
> Google Cloud rebranded **Vertex AI** to **Gemini Enterprise Agent Platform** (keeping underlying endpoints such as `aiplatform.googleapis.com` and ERB's `--vertex-ai` flag compatible). Terms and product features change over time; the official Google Cloud documentation on [Gemini Enterprise Agent Platform and Zero Data Retention](https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/zero-data-retention) is authoritative. ERB cannot verify or configure these settings on your behalf.

By default, Google Cloud does not use customer data to train foundation models under Google Cloud Customer Data Protection terms. However, achieving complete **Zero Data Retention (ZDR)** is a **project-level configuration** that you must perform in Google Cloud:

1. **Use Mode A (project + ADC), a billed project, and an explicit region**: Express keys (`AQ.`) and free tiers make no ZDR claim. Data residency guarantees apply only when you select an explicit regional location (e.g., `us`, `europe-west1`), rather than `global`.
2. **Disable in-memory caching**: Gemini caches inputs and outputs in memory for up to ~24 hours by default. Disable this project-wide using Google Cloud's `cacheConfig` API:
```bash
PROJECT_ID="your-gcp-project-id"
curl -X PATCH \
  -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  -H "Content-Type: application/json" \
  "https://us-central1-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/cacheConfig" \
  -d "{\"name\": \"projects/${PROJECT_ID}/cacheConfig\", \"disableCache\": true}"

# verify
curl -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  "https://us-central1-aiplatform.googleapis.com/v1/projects/${PROJECT_ID}/cacheConfig"
```
3. **Request the abuse-monitoring (prompt logging) exemption**: Google retains prompts temporarily for abuse monitoring by default. Contact your Google Cloud account team or submit an abuse monitoring exemption request. This generally requires an eligible invoiced billing account. Until granted, prompts may be retained for abuse monitoring.
4. **Avoid features that store data**: Do not enable grounding with Google Search, explicit context caching, Live API session resumption, model tuning/datasets, or Cloud Logging request-response payload logging on your Vertex endpoints. ERB does not enable these features; ensure they remain disabled project-wide.
5. **Verify and document**: Check and document your project settings (`cacheConfig` output, logging exclusions, explicit region) for compliance auditing. ERB cannot inspect or enforce project-level GCP policies.

#### 3. OpenRouter (`--openrouter`)
- **Default Model**: `cohere/north-mini-code:free`
- **Authentication**: `ERB_OPENROUTER_API_KEY` or `OPENROUTER_API_KEY` (from [openrouter.ai/keys](https://openrouter.ai/keys))

```bash
# Self-contained one-liner with custom frontier model:
ERB_OPENROUTER_API_KEY="sk-or-..." erboard review . --openrouter --model "anthropic/claude-3.5-sonnet"

# OpenRouter with enforced Zero Data Retention (routes strictly to ZDR endpoints):
ERB_OPENROUTER_API_KEY="sk-or-..." erboard review . --openrouter --zdr --model "anthropic/claude-3.5-sonnet"

# DeepSeek Reasoning Model via OpenRouter:
ERB_OPENROUTER_API_KEY="sk-or-..." erboard review . --openrouter --model "deepseek/deepseek-r1"

# Shell environment workflow:
export ERB_OPENROUTER_API_KEY="your-api-key"
erboard review . --openrouter --model "meta-llama/llama-3.3-70b-instruct"
```

> [!NOTE]
> Passing `--zdr` (or setting `ERB_OPENROUTER_ZDR=1`) automatically rejects `:free` models (such as `cohere/north-mini-code:free` or `openrouter/free`) upfront with exit code `2`, because free endpoints do not participate in OpenRouter's Zero Data Retention (ZDR) catalog.

#### 4. Ollama Local & Remote LAN (`--ollama`)
- **Default Model**: `qwen3.5:9b` (local), `gemma4:31b-cloud` (cloud)
- **Authentication**: None required for local; `ollama signin` for Ollama Cloud

```bash
# 100% Offline Local Inference (Zero data leaves your machine):
erboard review . --ollama --model "qwen3.5:9b"

# Ollama Cloud Inference (Proxied via local daemon, no API key needed):
ollama signin
erboard review . --ollama --model "gemma4:31b-cloud"

# Remote / LAN Ollama Server:
ERB_OLLAMA_BASE_URL="http://192.168.1.100:11434" erboard review . --ollama --model "llama3.3:70b"
```

> [!NOTE]
> When using an Ollama `-cloud` or `:cloud` model, your local Ollama daemon proxies the request to Ollama's cloud servers.

---

#### 5. Production Task & Workflow Recipes

Pair any provider with ERB workflow options for automated CI/CD enforcement, web reporting, or evaluations:

```bash
# CI/CD Quality Gate (Fail pipeline with exit code 1 if HIGH or CRITICAL issues exist):
erboard review . --vertex-ai --vertex-project "$GOOGLE_CLOUD_PROJECT" \
  --fail-on high --format json -o erb-report.json --no-confirmation

# Interactive HTML Report Dashboard (Serve locally and automatically open default browser):
erboard review . --gemini --serve

# Focused Security & Architecture Audit (Execute specific agent clusters):
erboard review . --openrouter --model "anthropic/claude-3.5-sonnet" \
  --profile security,architecture

# Offline Candidate Code Evaluation (Run isolated hiring assessment & generate markdown report):
erboard review ./candidate-submission --ollama --model "qwen3.5:9b" \
  --hiring-signals -o candidate-eval.md
```

---

## Data Privacy & Security for Private Repositories

### How ERB Handles Your Code

- **Targeted Code Transmission**: During `erboard review`, ERB sends selected file excerpts or chunked repository text (`--hiring-signals`) to your chosen LLM provider.
- **Interactive Data Privacy Notice & Confirmation**: When running interactively in a terminal, `erboard review` displays a provider-specific **Data Privacy & Processing Notice** detailing where code will be sent, the provider's retention/training policy (distinguishing local Ollama vs `:cloud` / remote Ollama, Vertex AI / Gemini Enterprise Agent Platform GCP project ADC vs Express keys, Gemini AI Studio tiers, and OpenRouter `:free` vs ZDR routes), and asks for explicit confirmation (`Proceed with sending repository context for review? (yes/no) [n]:`) before making any LLM calls. Pass `-y` / `--yes` / `--no-confirmation` (or set `ERB_NO_CONFIRMATION=1`) to skip this prompt in CI/CD or scripted workflows.
- **Automatic Secret & Key Exclusion**: Sensitive secret and credential files (`.env`, `.env.*` except safe templates like `.env.example`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.keystore`, `id_rsa*`, `id_ed25519*`, `*.tfvars`, `.npmrc`, `.pypirc`, `.netrc`, `credentials.json`, `.aws/`, and `.ssh/`) are automatically excluded from scanning and context dumps.
- **Provider-Level Data Retention**: Prompts cannot instruct a cloud LLM provider to delete server-side logs after processing; data retention and training policies are governed strictly by the provider and tier you select.

### Provider Privacy Comparison & Recommendations for Private Code

| Rank | Provider & Mode | Data Retention & Training Policy | Recommendation for Private Repos |
| :--- | :--- | :--- | :--- |
| **1 (Strictest Local)** | **Local Ollama** (`--ollama`, e.g., `qwen3.5:9b`) | **100% Local / Offline.** Zero code or metadata ever leaves your machine. | **Best for strict private, proprietary, or air-gapped repos.** |
| **1 (Premier Enterprise Cloud)** | **Google Cloud Vertex AI** (`--vertex-ai`) | **Enterprise Customer Data Protection & Optional ZDR.** Under Google Cloud terms, customer prompts and outputs are not used for model training. Zero Data Retention (ZDR) requires explicit project-level configuration (disable caching, abuse monitoring exemption, no payload logging; see [Configuring Zero Data Retention on Vertex AI](#configuring-zero-data-retention-zdr-on-vertex-ai)). Data residency boundaries apply to explicit regional locations (`us`, `europe-west1`, etc.), not `global`. Express keys (`AQ.`) make no ZDR claim. | **Premier choice for enterprise and private repos when configured for ZDR.** |
| **2** | **Ollama Cloud** (`--ollama --model gemma4:31b-cloud`) | Proxied via local Ollama to Ollama Cloud; per Ollama's policy, code is not stored, logged, or used for model training. | **Recommended** when you want large cloud model capability without training/retention. |
| **3** | **Google Gemini (Paid / Billing-Enabled Tier)** (`--gemini`) | Prompts/code are **not** used to train Google models under Paid API terms; abuse-monitoring logs are retained temporarily (configurable in Google Cloud/AI Studio). | **Safe for private repos** when using a billing-enabled project API key. |
| **4** | **OpenRouter (Paid Models with ZDR Enabled)** (`--openrouter --zdr`) | Depends on upstream provider; pass `--zdr` (or set `ERB_OPENROUTER_ZDR=1`) to enforce per-request Zero Data Retention (`provider.zdr: true`) and/or enable ZDR globally in `openrouter.ai/settings/privacy`. `--zdr` automatically rejects `:free` models because free endpoints do not participate in OpenRouter's ZDR catalog. | **Safe for private repos with Paid ZDR endpoints (`--zdr` + paid model).** |
| **5 (Public Only)** | **Free Tiers** (Gemini Free Tier & OpenRouter `:free` models like `cohere/north-mini-code:free`) | Free-tier endpoints are outside ZDR catalogs and may log prompts/completions or use them for model evaluation and training. | **Do NOT use for private/proprietary code.** Use for public or open-source repositories only. |

### Local Network Dashboard Security Note

By default, `erboard dashboard` binds to `0.0.0.0` so reports can be viewed across your local network/WSL, and users on shared networks can pass `--host 127.0.0.1` to restrict access strictly to `localhost`:

```bash
erboard dashboard . --host 127.0.0.1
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
| `full` | Comprehensive Defect Review | Executes all 24 Engineering Defect Review agents (1 foundation `repository-analyst` + 23 defect specialists), excluding the dedicated hiring-signals workflow. |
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
uv run erboard review . --profile architecture --profile security --profile caching
```

### Skipping Individual Agents

Use `--skip` to exclude specific agents without changing your profile:

```bash
# Skip a single agent
uv run erboard review . --skip devops

# Skip multiple agents (comma-separated or repeated flag)
uv run erboard review . --skip devops,caching
uv run erboard review . --skip devops --skip caching
```

### Agent Configuration (`agent_config.json`)

The `auto` profile is driven by a configurable JSON file. ERB resolves it using a **4-tier fallback hierarchy**:

1. `--agent-config <path>` — explicit CLI override
2. `<target-repo>/.erboard/agent_config.json` — per-repository config (commit alongside your code)
3. `~/.erboard/agent_config.json` — global user config (auto-created with defaults on first run)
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

## Implemented Agents & Execution Intents

ERB is architected around two fundamentally distinct execution intents. Because their goals differ, their underlying repository ingestion, token budgeting, and multi-agent coordination strategies are deliberately designed differently:

### Why Two Architectures? (Breadth via Narrow Slices vs. Depth via Full-Repo Chunking)

1. **Intent 1 — Engineering Defect Review (24 Agents = Breadth via Narrow Slices)**:
   - **Goal**: Uncover concrete bugs, security vulnerabilities, edge-case regressions, and operational hazards.
   - **Strategy**: Running 24 specialized agents across a multi-thousand-file repository all at once would rapidly overwhelm context windows and token quotas. Instead, `EvidenceSelector` extracts a high-signal slice of **12 to 24 targeted files and manifests** relevant to each discipline.
   - **Execution**: Specialist agents execute in topological order (with `repository-analyst` providing foundation context), each focusing deeply on its narrow evidence slice without blowing token limits. Overlapping findings are then consolidated by `ReviewSynthesisAgent`.

2. **Intent 2 — Hiring Signals Assessment (`hiring-signals` = Depth via 100% Full-Repo Chunking across 18 Dimensions)**:
   - **Goal**: Evaluate engineering craft, architectural maturity, documentation credibility, and work-sample completeness across the *entire* codebase.
   - **Strategy**: Evaluating hiring maturity from a 24-file sample produces misleading results—an author might have excellent testing in un-sampled directories or critical edge-case handling in omitted files. Therefore, `hiring-signals` requires **100% full-repository coverage**.
   - **Why a Consolidated Single Engine?**: If ERB launched 18 separate agents to inspect the full repository dump, the entire codebase would be transmitted **18 separate times**—generating an `18x` token expenditure and severe API rate-limit delays. Instead, `HiringSignalAgent` consolidates all 18 evaluation dimensions, 4 evidence states, and 3 stakeholder lenses into a single, unified execution engine. It walks the entire codebase (`context.md`), partitions it into sequential `<= 175k`-token chunks along file boundaries, and analyzes 100% of the repository at **1x token cost**.

### Execution Intent Comparison

| Dimension | Intent 1: Engineering Defect Review | Intent 2: Hiring Signals Assessment |
| :--- | :--- | :--- |
| **CLI Command** | `erboard review <repo>` (or `--profile <name>`) | `erboard review <repo> --hiring-signals` |
| **Execution Model** | 24 independent specialist agents executed via topological dependency graph | 1 unified full-repo engine (`HiringSignalAgent`) analyzing sequential chunks |
| **Repository Ingestion** | High-signal sample of 12–24 files & manifests selected by `EvidenceSelector` | 100% repository context dump (`context.md`), safely chunked at `<= 175k` tokens |
| **Evaluation Scope** | Defect hunting within specific engineering boundaries (Architecture, Security, etc.) | 18 dimensions, 4 evidence states, and 3 stakeholder evaluation lenses |
| **Consolidation & Pacing**| `ReviewSynthesisAgent` deduplicates findings across specialists | Sequential chunk evaluation with `AdaptiveRatePacer` & signal forwarding |
| **Token Efficiency** | Narrow discipline slices prevent context explosion across 24 agents | 18 dimensions consolidated into 1 chunked pass (`1x` vs `18x` token cost) |
| **Output Dashboard** | Defect Review Dashboard (`report.html`) with triage, file grouping & delta diffs | Stakeholder Dossier (`hiring-signals-report.html`) with KPI scorecard & markdown export |

---

### 1. Intent: Engineering Defect Review (`erboard review <repo>`) — 24 Agents

The Defect Review suite consists of **24 specialized agents** (1 foundation agent + 23 defect specialists). Every specialist agent depends on and consumes the structured intelligence produced by `repository-analyst`:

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

---

### 2. Intent: Hiring Signals Assessment (`erboard review <repo> --hiring-signals`) — Full-Repository 18-Dimension Engine

The Hiring Signals engine (`HiringSignalAgent`) runs as a dedicated, isolated assessment workflow that evaluates the repository as an engineering portfolio piece across 100% of its codebase:

| Component / Layer | Specification | Details |
| :--- | :--- | :--- |
| **Agent Name** | `hiring-signals` (`HiringSignalAgent`) | Full-repository engineering portfolio and craft evaluation engine. |
| **Execution Mode** | Chunked Sequential Pipeline | Analyzes full repository dump (`context.md`) in partitioned chunks (`<= 175k` tokens). |
| **Rate Pacing** | `AdaptiveRatePacer` | 0s delay for paid keys; dynamic rolling 60s window pacing on quota discovery/rate limits. |
| **18 Evaluated Dimensions** | Comprehensive Portfolio Matrix | 1. Code Craft & Professionalism<br>2. Repository Organization & Hygiene<br>3. Architecture & Technical Decision-Making<br>4. Testing & Verification Discipline<br>5. Tooling, Automation & DevEx<br>6. CI/CD & Delivery Maturity<br>7. Reliability & Operational Readiness<br>8. Security & Privacy Maturity<br>9. Documentation & Technical Communication<br>10. API, Integration & Interoperability<br>11. Data Engineering, Persistence & Messaging<br>12. Performance & Resource Efficiency<br>13. Product Thinking & Workflow Completeness<br>14. Collaboration & Team-Readiness Signals<br>15. Ownership & Engineering Judgment<br>16. Project Completeness & Portfolio Presentation<br>17. Evidence Quality & Traceable Claims<br>18. Project-Specific Signals (adapted to CLI, Service, Worker, etc.) |
| **4 Evidence States** | Calibrated Signal Categorization | - **Demonstrated Strengths** (emerald): Concrete, verifiable evidence of sound engineering.<br>- **Potential Signals** (cyan/indigo): Emerging strengths with minor areas to confirm.<br>- **Actionable Polish Gaps** (amber/rose): Definite gaps or omissions easily remediated.<br>- **Unknowns** (slate): Areas lacking positive evidence to evaluate. |
| **3 Stakeholder Lenses** | Multi-Audience Synthesis | - **🎯 Executive Brief**: High-level candidate maturity for engineering leadership.<br>- **🤝 Recruiter & Hiring Manager Lens**: Non-technical clarity, purpose, and work-sample readiness.<br>- **⚙️ Senior Engineer & Architect Lens**: Modularity, test rigor, error safety, and code craft. |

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
uv run erboard review . --format json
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

ERB generates rich, self-contained, offline HTML dashboards stored in `~/.erboard/reports/<project-name>/`:

- **Defect Review Dashboard (`report.html`, `style.css`, `main.js`)**: Focuses on triage, root-cause themes, severity prioritization, file grouping, consensus provenance, and delta diff comparison between historical evaluation runs.
- **Report Manifest (`manifest.json`)**: Automatically indexes all `<project>_report_<ddmmyyyy_hhmmss>.json` files newest-first.

To view or serve your dashboards locally at any time without re-running an LLM review:

```bash
# Open dashboard for the current project
erboard dashboard .
# or by alias:
erboard reports .

# Specify port or host
erboard dashboard . --port 9000

# Refresh UI assets (report.html, main.js, style.css, docs.json) to latest templates
erboard dashboard . --refresh-ui

# Refresh all historical project dashboards at once
erboard dashboard --all --refresh-ui
```

### When & Why to Run `--refresh-ui`

Running `erboard dashboard . --refresh-ui` (or across all projects with `--all`) rebuilds UI assets directly from packaged templates:

- **Zero Token Cost (< 1s)**: Overwrites `report.html`, `style.css`, `main.js`, and `docs.json` in `< 1` second without invoking any LLM providers or spending tokens.
- **Post-Upgrade Feature Sync**: Run after upgrading ERB to instantly upgrade existing review and hiring signals reports with the latest dashboard features, triage filters, and styling enhancements.
- **Report Manifest Refresh**: Automatically re-indexes `~/.erboard/reports/<project>/` whenever you manually add, move, or clean up historical report JSON files, updating the dashboard dropdown immediately.

---

## Hiring Signals Assessment (`--hiring-signals`)

The **Hiring Signals Assessment** is completely separated from the standard defect review flow:

- **No Interactive Interruption**: Running `erboard review .` focuses 100% on standard engineering defects and **never** asks interactively whether to include hiring signals.
- **Explicit Trigger**: To assess engineering craft, architectural maturity, and hiring signals, explicitly pass `--hiring-signals`:

```bash
# Run isolated full-repo hiring signals assessment on current repo:
erboard review . --hiring-signals

# Or analyze another repository:
erboard review /path/to/my-repo --hiring-signals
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

### Dedicated Report Artifacts (`~/.erboard/reports/<project-name>/`)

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
erboard dashboard . --hiring-signals
# or
erboard reports . --hiring-signals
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
uv run erboard dashboard <repository-or-project-name> --hiring-signals --refresh-ui
# or via:
uv run erboard reports <repository-or-project-name> --hiring-signals --refresh-ui
```

**What this does**:
- **Re-scans** your project directory (`~/.erboard/reports/<project_name>/`) for all files matching `<project>_hiring-signals_report_<ddmmyyyy_hhmmss>.json`.
- **Re-builds `hiring-signals_manifest.json`** sorted chronologically with the newest report as `latest`.
- **Refreshes the UI assets** (`hiring-signals-report.html`, `portfolio.js`, `portfolio.css`) and opens the dashboard with the updated dropdown.

> [!TIP]
> **Alternative (Automatic Dynamic Scan)**:
> If your dashboard server is already running, you can simply delete `hiring-signals_manifest.json`:
> ```bash
> rm ~/.erboard/reports/<project_name>/hiring-signals_manifest.json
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
          uv run erboard review . \
            --profile quality \
            --fail-on high \
            --format json \
            --no-confirmation \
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
| `ERB_GEMINI_MODEL` | Model override for Google Gemini. | `gemini-3.5-flash-lite` |
| `ERB_VERTEX_PROJECT` | Google Cloud project ID for Vertex AI (enables ADC/IAM mode). | *None* (or `GOOGLE_CLOUD_PROJECT`) |
| `ERB_VERTEX_LOCATION` | Region / location for Vertex AI (configured in `~/.erboard/vertex_locations.json`). | `global` (or `GOOGLE_CLOUD_LOCATION`) |
| `ERB_VERTEX_API_KEY` | API key for Vertex AI Express Mode (alternative to ADC). | *None* |
| `ERB_LLM_MODEL` | Fallback model name for Google Gemini and Vertex AI. | *None* |
| `ERB_LLM_TIMEOUT_SECONDS` | Maximum timeout in seconds per provider request. | `60.0` (Gemini, OpenRouter), `300.0` (Ollama) |
| `ERB_LLM_MAX_RETRIES` | Maximum retry attempts for failed provider requests. | `2` |
| `ERB_OPENROUTER_API_KEY` | API key for OpenRouter inference. | *None* |
| `ERB_OPENROUTER_MODEL` | Model override for OpenRouter. | `google/gemini-2.5-flash` |
| `ERB_OPENROUTER_BASE_URL` | Base API URL for OpenRouter. | `https://openrouter.ai/api/v1` |
| `ERB_OLLAMA_MODEL` | Model override for local Ollama. | `qwen3.5:9b` |
| `ERB_OLLAMA_BASE_URL` | Base API URL for local Ollama service. | `http://localhost:11434` |
| `ERB_OLLAMA_REASONING_EFFORT` | Optional reasoning effort for Ollama (e.g., `none`, `low`, `medium`, `high`). | *None* |

Regional Vertex AI endpoints and recommendation metadata are packaged and installed to `~/.erboard/vertex_locations.json` for interactive region selection and autocompletion.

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
erboard/
├── src/erb/
│   ├── agents/               # 25 review agents, registry, runner
│   │   ├── repository_analyst/
│   │   ├── architecture/
│   │   ├── security/
│   │   ├── code_quality/
│   │   └── ...
│   ├── cli.py                # Typer CLI entrypoint and commands
│   ├── completion.py         # Zero-latency terminal autocomplete (bash, zsh, fish)
│   ├── context/              # Context assembly for agent execution
│   ├── core/                 # Findings, priorities, severities, agent contracts
│   ├── evidence/             # Evidence selector and models
│   ├── llm/                  # Providers (Gemini, OpenRouter, Ollama) and factories
│   ├── policy/               # Quality gates, thresholds, and policy evaluation
│   ├── progress/             # Rich live terminal progress reporting
│   ├── report/               # Report models, renderers, text and JSON builders
│   ├── reporting/            # HTML dashboard server, templates, and formatting
│   ├── repository/           # Static repository analysis and intelligence
│   ├── review/               # ReviewConfig, ReviewRunner, profiles, AgentConfig, auto-selection
│   └── synthesis/            # Multi-agent synthesis, deduplication, and themes
├── tests/                    # automated unit, integration, and E2E tests
├── docs/                     # Technical documentation and architecture diagrams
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
