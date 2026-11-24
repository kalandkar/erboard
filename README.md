<div align="center">

<img src="docs/assets/erboard-icon.svg" alt="ERBoard" width="128" height="128" />

# ERBoard

Evidence-grounded, multi-agent engineering reviews.<br/>
Run repository audits and engineering craft reviews locally or in CI.

[About](#about) · [Installation](#installation) · [Quick Start](#quick-start) · [Contributing](https://github.com/kalandkar/erboard/blob/main/CONTRIBUTING.md) · [Developing](https://github.com/kalandkar/erboard/blob/main/HACKING.md)

</div>

## About

**ERBoard (Engineering Review Board)** is a multi-agent engineering review CLI tool built to evaluate software repositories across production engineering disciplines. Rather than acting as a simple code wrapper or generic prompt assistant, this tool orchestrates specialized review agents—each focused on a specific discipline—operating on static repository intelligence and structured code evidence.

Specialist findings are consolidated and synthesized by a dedicated synthesis agent to eliminate duplicates, surface cross-cutting architectural themes, and derive actionable priorities. The resulting findings can then be evaluated against deterministic quality gates to enforce engineering standards in local development and continuous integration.

For more details, see [ERBoard Documentation](https://github.com/kalandkar/erboard/blob/main/docs/README.md).

---

## Who It’s For & How ERBoard Helps

- **Technical Recruiters & Hiring Managers:** Evaluate candidate repositories and take-home assignments in minutes—turning the entire codebase into a structured hiring dossier across **18 engineering craft dimensions**, **4 calibrated evidence states**, and **3 stakeholder lenses** (Executive, Recruiter/Hiring Manager, and Senior Architect), with explicit notes on what to verify in a live interview.

- **Tech Leads & Staff Architects:** Uncover systemic bottlenecks, cross-module coupling, and silent architectural decay that shallow, diff-only bots miss by orchestrating up to **24 domain-specialized agents** across a dependency-aware DAG with **cross-agent deduplication and consensus provenance**.

- **Solo Founders & Startup Engineers:** Ship to production with confidence using an on-demand **24-discipline virtual engineering review board** in your terminal—flagging critical security, reliability, and production-readiness gaps before real users hit them, complete with remediation steps and copy-ready AI fix prompts.

- **DevOps & Platform Engineers:** Enforce reproducible CI/CD quality gates backed by **verifiable repository evidence**, strict JSON schema validation, and deterministic exit codes.

- **Privacy-First & Regulated Teams:** Maintain full control over proprietary source code—run **100% offline with local Ollama models**, or use cloud providers with data-protection controls (**OpenRouter Zero Data Retention** or **Google Cloud Vertex AI**) and automatic secret exclusion.

- **Software Engineers & Job Seekers:** Catch and fix engineering blind spots across security, reliability, and code quality before code reviews or technical interviews—and benchmark portfolio projects to surface **Demonstrated Strengths**, **Potential Signals**, and **Actionable Polish Gaps** with guidance on closing each one.

---

## Key Features

### Multi-Agent Execution & Profiles
- **Dual Review Intents:** Run targeted engineering defect reviews across specialized agents or full-repository craft assessments via `--hiring-signals` (see [Implemented Agents & Execution Intents](#implemented-agents--execution-intents)).
- **Context-Aware Auto Profile:** Automatically adapts agent selection to repository context and supports multi-profile runs, agent skipping, and layered configuration overrides (see [Review Profiles](#review-profiles)).

### Evidence Grounding & CI/CD Quality Gates
- **Evidence-Grounded Synthesis:** Ties findings to repository evidence, deduplicates overlapping specialist output, and derives deterministic `P0`–`P3` priorities (see [Findings & Quality Gates](#findings--quality-gates)).
- **Enforceable Quality Gates:** Fails builds deterministically via `--fail-on` and standardized exit codes for local checks and CI/CD pipelines (see [CI/CD Integration](#cicd-integration)).

### Providers, Privacy & Offline Portability
- **Flexible Cloud & Local Inference:** Supports Google Gemini, Google Cloud Vertex AI, OpenRouter (including `--zdr`), and local or cloud Ollama models (see [LLM Providers](#llm-providers)).
- **Privacy Guardrails:** Excludes sensitive credentials automatically, prompts for confirmation before sending code interactively, and supports local execution for private repositories (see [Data Privacy & Security for Private Repositories](#data-privacy--security-for-private-repositories)).

### Developer UX, Checkpoints & Reports
- **Resumable Runs & Clean Cancellation:** Supports checkpoint recovery, live terminal progress, and clean `Ctrl+C` exits without partial JSON output (see [Progress and Cancellation](#progress-and-cancellation)).
- **Autocomplete & Unified Reporting:** Includes `<Space>` / `<Tab>` shell completions (`bash`, `zsh`, `fish`), structured JSON output, and offline local HTML dashboards (see [Interactive HTML Dashboards & Reports](#interactive-html-dashboards--reports)).

---

## How ERBoard Fits Alongside Other Tools

| Tool Category | Best Used For | Where ERBoard Complements It |
| :--- | :--- | :--- |
| **Linters & SAST** *(Ruff, ESLint, Semgrep)* | Millisecond syntax, formatting, and deterministic AST rules on every save. | Catches cross-file architectural coupling, reliability gaps, and design issues that AST rules cannot express. |
| **PR-Diff Review Bots** | Fast line-by-line feedback on small pull-request diffs inside GitHub/GitLab. | Audits the *entire* repository holistically across up to 24 engineering disciplines—locally, offline, or in CI without SaaS lock-in. |
| **Ad-Hoc Frontier Chats** | Interactive exploration and quick one-off code questions. | Enforces scoped evidence grounding (`ev-...`), validated JSON schemas, deduplicated `P0–P3` priorities, resumable checkpoints, and deterministic CI exit codes. |

---

## Installation

ERBoard can be installed globally as a standalone CLI tool or run without installing.

### Prerequisites

Before installing ERBoard, ensure your environment meets the following requirements:

- **Operating System**: Linux (x86_64, aarch64), macOS (Intel, Apple Silicon), or native Windows (PowerShell 5.1+ / PowerShell 7+, or via WSL).
- **Python**: Version `3.13` or newer (required by core dependencies and typing constructs).
- **Package Manager (Optional but recommended)**: [`uv`](https://docs.astral.sh/uv/) or [`pipx`](https://pipx.pypa.io/) for isolated standalone tool installation.
- **LLM Access**:
  - Cloud: Google Gemini API key (`ERB_GEMINI_API_KEY`) or OpenRouter API key (`ERB_OPENROUTER_API_KEY`).
  - Local: [Ollama](https://ollama.ai/) running locally (`http://localhost:11434`) with supported models (e.g., `qwen3.5:9b`).

> [!IMPORTANT]
> ERBoard strictly requires **Python 3.13 or newer**. Standalone tool installations via `uv tool` or `pipx` must be configured with a Python 3.13+ runtime (e.g., `uv python install 3.13`).

### Option A: One-Line Installer (Recommended)

#### Linux, macOS, or WSL

Install ERBoard globally with a single command:

```bash
curl -fsSL https://raw.githubusercontent.com/kalandkar/erboard/main/install.sh | bash
```

The installer automatically detects `uv`, `pipx`, or standard Python `>= 3.13`, installs the standalone executable to `~/.local/bin/erboard`, and prompts to configure your credentials.

#### Native Windows (PowerShell 5.1+ / PowerShell 7+)

Install ERBoard globally on native Windows from PowerShell:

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

### Option B: Global Install via `uv tool` or `pipx` (PyPI)

```bash
# Using uv (fastest — installs from PyPI)
uv tool install --python 3.13 erboard

# Using pipx (from PyPI)
pipx install erboard

# Bleeding edge (directly from GitHub main branch; requires git)
uv tool install --python 3.13 git+https://github.com/kalandkar/erboard.git
```

### Option C: Run Without Installing (`uvx`)

Try ERBoard with nothing installed permanently. [uv](https://docs.astral.sh/uv/) downloads the PyPI package into a temporary cached environment and runs it across Linux, macOS, and Windows.

```bash
# Run the latest release from PyPI (Linux, macOS, and Windows)
uvx --python 3.13 erboard review .

# Pin a specific PyPI release version
uvx --python 3.13 erboard==0.1.0 review .

# Or run the unreleased main branch directly from GitHub
uvx --python 3.13 --from git+https://github.com/kalandkar/erboard.git erboard review .
```

Providing credentials: `erboard setup` saves your settings permanently to `~/.erboard/.env`, so for a one-time run you can pass your API key inline as an environment variable instead (or swap in `--vertex-ai`, `--openrouter`, or `--ollama`):

#### Linux, macOS, or WSL (Bash / Zsh)

```bash
ERB_GEMINI_API_KEY="your_key" uvx --python 3.13 erboard review .
```

#### Native Windows (PowerShell)

```powershell
$env:ERB_GEMINI_API_KEY="your_key"; uvx --python 3.13 erboard review .
```

You can also keep your keys in `~/.erboard/.env` (`%USERPROFILE%\.erboard\.env` on Windows) or in the target repo's `.erboard/.env` / `.env` (see [Configuration](#configuration--layered-environment-resolution)). They will be picked up automatically.

#### Notes

- Requires Python 3.13. `uv` will fetch Python 3.13 automatically if it is not installed locally.
- The first run is slower while dependencies download. Later runs reuse the local cache.
- Reports are written to the target repository (with `-o`) or `~/.erboard/reports/`, so they remain after the temporary environment is gone.
- To keep `erboard` permanently, use [Option A](#option-a-one-line-installer-recommended) or [Option B](#option-b-global-install-via-uv-tool-or-pipx-pypi).

### Verify Installation
Confirm the CLI is on your `PATH` and check the installed build:

```bash
erboard version
```

---

### Uninstallation

To cleanly remove ERBoard from your system:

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

ERBoard resolves configuration with a 3-tier precedence hierarchy:

```text
1. Shell Process Environment (Highest priority: export ERB_GEMINI_API_KEY=...)
       ↓
2. Target Repository .env (<target-repo>/.erboard/.env or <target-repo>/.env)
       ↓
3. Global User Configuration (~/.erboard/.env, configured via 'erboard setup')
```

### Interactive Setup (`erboard setup`)

> [!NOTE]
> This step is optional if you already configured your provider and credentials during the installer (see [Option A: One-Line Installer (Recommended)](#option-a-one-line-installer-recommended)).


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

The ERBoard CLI entry point is `erboard` (run with `uv run erboard` or installed directly).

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
| `erboard version` | *None* | Display the installed ERBoard version. |

---

### Terminal Autocomplete (<Space> & <Tab>)

ERBoard includes a zero-latency terminal autocomplete experience for `bash`, `zsh`, and `fish` triggered on `<Space>` and `<Tab>`, featuring a highlight theme and commands ordered by practical relevance:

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
│   version     Display the installed ERBoard version                      │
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
| **Fresh Start** | `--fresh` | *Flag* | `False` | Discard existing checkpoint and start a fresh review from scratch (resumes automatically by default). |
| **Fail Fast** | `--fail-fast` | *Flag* | `False` | Abort review immediately if any specialist agent fails. |
| **Debug** | `--debug` | *Flag* | `False` | Emit diagnostics (provider timing, retry events, Ollama thinking trace) to stderr. |
| **Skip Confirmation** | `-y`, `--yes`, `--no-confirmation` | *Flag* | `False` | Skip interactive data privacy confirmation prompt before sending code (also honors `ERB_NO_CONFIRMATION=1`). |

*(Note: Provider flags, `--model`, `--debug`, and `-y`/`--yes`/`--no-confirmation` can also be specified before the subcommand, e.g., `erboard -y --debug review .`)*

---

## LLM Providers

ERBoard includes a configuration-driven provider layer supporting cloud and local inference:

| Provider | CLI Selection | Default Model | Required API Key | Optional Environment Variables |
| :--- | :--- | :--- | :--- | :--- |
| **Google Gemini** | `--gemini` *(default)* | `gemini-3.5-flash-lite` | `ERB_GEMINI_API_KEY` | `ERB_GEMINI_MODEL`, `ERB_LLM_MODEL` |
| **Google Cloud Vertex AI** | `--vertex-ai`, `--vertex` | `gemini-3.5-flash-lite` | *None (ADC / IAM)* or `ERB_VERTEX_API_KEY` | `ERB_VERTEX_PROJECT`, `ERB_VERTEX_LOCATION`, `ERB_VERTEX_API_KEY`, `~/.erboard/vertex_locations.json` |
| **OpenRouter** | `--openrouter` | `cohere/north-mini-code:free` | `ERB_OPENROUTER_API_KEY` | `ERB_OPENROUTER_MODEL`, `ERB_OPENROUTER_BASE_URL`, `ERB_OPENROUTER_ZDR` |
| **Ollama** | `--ollama` | `qwen3.5:9b` (local), `gemma4:31b-cloud` (cloud) | *None (Local or signed-in `ollama signin`)* | `ERB_OLLAMA_MODEL`, `ERB_OLLAMA_BASE_URL` |

### Choosing the Right Model for Reviews

Because ERBoard orchestrates up to **24 specialist agents** that emit strict **structured JSON schemas** across **50k–175k token** repository slices, model architecture matters more than raw benchmark hype. Choose models using these four criteria:

1. **Native Structured JSON Output (`json_schema`):** Prioritize models with native structured-output or schema-guided tool calling. While ERBoard includes `<think>`-tag stripping, JSON auto-repair, and self-healing format retries, models with native schema adherence complete reviews faster with zero retry overhead.
2. **Reasoning Models & Thinking Budgets:** Reasoning models excel at tracing cross-file security flaws, race conditions, and architectural coupling—provided they leave enough completion budget and time to emit the final JSON payload.
   - **Moderate / Configurable Reasoning (Best):** Models like `gemini-3.5-flash-lite`, `qwen3.5:9b`, and `gemma4:31b-cloud` deliver strong multi-step code reasoning without stalling.
   - **Heavy Reasoning Models (Tune Timeout/Effort):** Deep reasoning models (e.g., `deepseek/deepseek-r1`, or `70B+` thinking models) can spend >60s generating reasoning traces on large prompts. Increase `ERB_LLM_TIMEOUT_SECONDS=180` (default is `60s` for cloud APIs) or tune `ERB_OLLAMA_REASONING_EFFORT=low` (or `none` for fast local runs).
3. **Parameter Scale (`XB`) & Mixture-of-Experts (MoE) Sweet Spots:**
   - **`1.5B–3B` (Lightweight Local / Smoke Testing):** Fits in `<= 2 GB` VRAM (e.g., `qwen2.5-coder:1.5b` or `3b`). Best for fast CLI smoke tests and small fixtures; may miss subtle cross-module architectural bugs on large repositories.
   - **`8B–14B` (Recommended Local Daily Driver):** Models like `qwen3.5:9b` (`~6–8 GB` VRAM) provide the best local balance of code comprehension, valid JSON structure, and speed.
   - **`24B–35B` Dense or `3B–4B` Active MoE (Recommended Sweet Spot):** Models like `gemma4:31b-cloud`, `cohere/north-mini-code:free`, and `recursive/flint:free` combine deep codebase reasoning with fast token throughput.
   - **`70B+` & Frontier Models (Deepest Audits):** Models like `llama3.3:70b`, `anthropic/claude-3.5-sonnet`, and `gemini-2.5-pro` yield the highest precision for pre-release security audits, complex distributed systems, and `--hiring-signals` evaluations.

4. **Large Context Window (`>= 128k`) & High TPM Quota:** `repository-analyst` routinely sends **50k–80k input tokens** on the first step, and `--hiring-signals` processes up to **175k tokens per chunk**. Choose models with at least a **128k–256k context window** and sufficient Tokens-Per-Minute (TPM) limits.

#### Recommended Models by Use Case

> [!NOTE]
> Treat these as verified starting points—newer or higher-tier models with native structured JSON output work equally well or better. Models smaller than 8B (local) or with < 128k context may miss cross-file issues.

| Use Case | Recommended Models | Why They Work Well |
| :--- | :--- | :--- |
| **Fast Default & CI/CD Gates** | `gemini-3.5-flash-lite` *(Gemini / Vertex)*<br>`gemini-2.5-flash` *(Gemini / Vertex / OpenRouter)* | Native JSON schema support, 1M context window, low latency, and reliable precision for automated `--fail-on` PR gates. |
| **Deep Architecture & Security Audits** | `gemini-2.5-pro` *(Gemini / Vertex)*<br>`anthropic/claude-3.5-sonnet` *(OpenRouter / ZDR)*<br>`deepseek/deepseek-r1` *(OpenRouter, set timeout `180s`)* | Strong multi-file reasoning for systemic architecture, concurrency, and subtle security vulnerabilities. |
| **Free Cloud Tier (Public Repos)** | `cohere/north-mini-code:free` *(OpenRouter)*<br>`recursive/flint:free` *(OpenRouter)*<br>`gemini-3.5-flash-lite` *(Google AI Studio Free Tier)* | Built for codebase investigation with `256k` context and native structured outputs; avoid low-TPM free endpoints (`<= 15k TPM`) on large repos. |
| **100% Offline Local (`--ollama`)** | `qwen3.5:9b` *(8 GB+ VRAM — recommended)*<br>`qwen2.5-coder:1.5b` *(2 GB VRAM — lightweight)* | Zero data leaves your machine; local Ollama enforces grammar-constrained JSON output. |
| **Large Cloud Model via Ollama** | `gemma4:31b-cloud` *(Ollama Cloud)*<br>`qwen3-coder:480b-cloud` *(Ollama Cloud)* | Runs frontier-scale parameter counts via `ollama signin` without needing dedicated local GPU VRAM. |

> [!TIP]
> Run `erboard models` to inspect recommended and available models for your configured provider, or press `<Space>` / `<Tab>` after `--model` in your terminal to browse `[RECOMMENDED]` tags directly in shell autocomplete.

### Ready-to-Use Provider Command Recipes

ERBoard supports direct inline execution one-liners, persistent shell environment configurations, and task-oriented workflow combinations.

#### 1. Google Gemini (Google AI Studio)
- **Default Model**: `gemini-3.5-flash-lite`
- **Authentication**: `ERB_GEMINI_API_KEY` or `GEMINI_API_KEY` (from [Google AI Studio](https://aistudio.google.com/apikey))

```bash
# Self-contained one-liner with model override:
ERB_GEMINI_API_KEY="AIza..." erboard review . --model gemini-3.5-flash-lite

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
> - **Mode A (Enterprise ADC / IAM)**: Activated when a GCP project ID is supplied (`--vertex-project`, `ERB_VERTEX_PROJECT`, or `GOOGLE_CLOUD_PROJECT`). In this mode, ERBoard uses `gcloud auth application-default login` or service account credentials and strictly sets `api_key=None`.
> - **Mode B (Express API Key Mode)**: Activated when `ERB_VERTEX_API_KEY` is provided without a GCP project ID.
> Supplying both an API key and a project ID simultaneously will raise an SDK configuration conflict.

> [!TIP]
> - **Terminal Autocomplete**: Press `<Tab>` or `<Space>` on `--vertex-location` to dynamically search and select from all 23 global regions loaded from `~/.erboard/vertex_locations.json`.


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

Pair any provider with ERBoard workflow options for automated CI/CD enforcement, web reporting, or evaluations:

```bash
# CI/CD Quality Gate (Fail pipeline with exit code 1 if HIGH or CRITICAL issues exist):
erboard review . --vertex-ai --vertex-project "$GOOGLE_CLOUD_PROJECT" \
  --fail-on high --format json -o erboard-report.json --no-confirmation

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

### How ERBoard Handles Your Code

- **Targeted Code Transmission**: During `erboard review`, ERBoard sends selected file excerpts or chunked repository text (`--hiring-signals`) to your chosen LLM provider.
- **Interactive Data Privacy Notice & Confirmation**: When running interactively in a terminal, `erboard review` displays a provider-specific **Data Privacy & Processing Notice** detailing where code will be sent, the provider's retention/training policy (distinguishing local Ollama vs `:cloud` / remote Ollama, Vertex AI / Gemini Enterprise Agent Platform GCP project ADC vs Express keys, Gemini AI Studio tiers, and OpenRouter `:free` vs ZDR routes), and asks for explicit confirmation (`Proceed with sending repository context for review? (yes/no) [n]:`) before making any LLM calls. Pass `-y` / `--yes` / `--no-confirmation` (or set `ERB_NO_CONFIRMATION=1`) to skip this prompt in CI/CD or scripted workflows.
- **Automatic Secret & Key Exclusion + Local Redaction**: ERBoard respects `.gitignore` and `.erboardignore`, excludes sensitive secret and credential files (`.env`, `.env.*` except safe templates like `.env.example`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.jks`, `*.keystore`, `*.ppk`, `*.kdbx`, `*.tfvars`, `*.tfvars.json`, `id_rsa*`, `id_ed25519*`, `id_ecdsa*`, `id_dsa*`, `.npmrc`, `.pypirc`, `.netrc`, `.pgpass`, `.htpasswd`, `.dockercfg`, `auth.json`, `credentials*.json`, `keys*.json`, `secrets.*`, `service-account*.json`, `client_secret*.json`, `firebase-adminsdk*.json`, `.aws/`, `.ssh/`, `.gnupg/`, `secrets/`), and deterministically redacts inline secret literals locally (`<REDACTED_SECRET:...>`) before sending repository context to any LLM provider, writing `context.md`, or serving files via the dashboard API.
- **Provider-Level Data Retention**: Prompts cannot instruct a cloud LLM provider to delete server-side logs after processing; data retention and training policies are governed strictly by the provider and tier you select.

### Provider Privacy Comparison & Recommendations for Private Code

| Rank | Provider & Mode | Data Retention & Training Policy | Recommendation for Private Repos |
| :--- | :--- | :--- | :--- |
| **1 (Strictest Local)** | **Local Ollama** (`--ollama`, e.g., `qwen3.5:9b`) | **100% Local / Offline.** Zero code or metadata ever leaves your machine. | **Best for strict private, proprietary, or air-gapped repos.** |
| **1 (Premier Enterprise Cloud)** | **Google Cloud Vertex AI** (`--vertex-ai`) | **Enterprise Customer Data Protection & Optional ZDR.** Under Google Cloud terms, customer prompts and outputs are not used for model training. Zero Data Retention (ZDR) requires explicit project-level configuration (disable caching, abuse monitoring exemption, no payload logging; see [Configuring Zero Data Retention on Vertex AI](docs/vertex-ai-zdr.md). Data residency boundaries apply to explicit regional locations (`us`, `europe-west1`, etc.), not `global`. Express keys (`AQ.`) make no ZDR claim. | **Premier choice for enterprise and private repos when configured for ZDR.** |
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

You can specify `--profile` multiple times to run targeted multi-discipline reviews. ERBoard computes the deterministic union of the requested agents, ensures prerequisites run first, and executes each agent exactly once:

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

The `auto` profile is driven by a configurable JSON file. ERBoard resolves it using a **4-tier fallback hierarchy**:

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

ERBoard is architected around two fundamentally distinct execution intents. Because their goals differ, their underlying repository ingestion, token budgeting, and multi-agent coordination strategies are deliberately designed differently:

### Why Two Architectures? (Breadth via Narrow Slices vs. Depth via Full-Repo Chunking)

1. **Intent 1 — Engineering Defect Review (24 Agents = Breadth via Narrow Slices)**:
   - **Goal**: Uncover concrete bugs, security vulnerabilities, edge-case regressions, and operational hazards.
   - **Strategy**: Running 24 specialized agents across a multi-thousand-file repository all at once would rapidly overwhelm context windows and token quotas. Instead, `EvidenceSelector` extracts a high-signal slice of **12 to 24 targeted files and manifests** relevant to each discipline.
   - **Execution**: Specialist agents execute in topological order (with `repository-analyst` providing foundation context), each focusing deeply on its narrow evidence slice without blowing token limits. Overlapping findings are then consolidated by `ReviewSynthesisAgent`.

2. **Intent 2 — Hiring Signals Assessment (`hiring-signals` = Depth via 100% Full-Repo Chunking across 18 Dimensions)**:
   - **Goal**: Evaluate engineering craft, architectural maturity, documentation credibility, and work-sample completeness across the *entire* codebase.
   - **Strategy**: Evaluating hiring maturity from a 24-file sample produces misleading results—an author might have excellent testing in un-sampled directories or critical edge-case handling in omitted files. Therefore, `hiring-signals` requires **100% full-repository coverage**.
   - **Why a Consolidated Single Engine?**: If ERBoard launched 18 separate agents to inspect the full repository dump, the entire codebase would be transmitted **18 separate times**—generating an `18x` token expenditure and severe API rate-limit delays. Instead, `HiringSignalAgent` consolidates all 18 evaluation dimensions, 4 evidence states, and 3 stakeholder lenses into a single, unified execution engine. It walks the entire codebase (`context.md`), partitions it into sequential `<= 175k`-token chunks along file boundaries, and analyzes 100% of the repository at **1x token cost**.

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

During execution, ERBoard displays live stage-by-stage progress via Rich terminal indicators:
- Plan resolution and agent discovery
- Current agent execution and elapsed timing
- Specialist review completion
- Deduplication and synthesis
- Quality gate policy evaluation

### Checkpoints & Resuming

- **Resume by Default:** If a review is cancelled or interrupted before completion, ERBoard saves checkpoint progress and automatically resumes from where it left off on the next run.
- **Starting Fresh:** Pass flag `--fresh` to discard any saved checkpoint and run a completely new review from scratch.

### Graceful Cancellation

If interrupted via `Ctrl+C` (`SIGINT`):
- Active spinners and live displays are immediately cleaned up.
- Active agent execution is marked as cancelled.
- The CLI terminates immediately with exit code `130`.
- No corrupt or partial JSON report is emitted.

---

## JSON Output Schema

When running with `--format json`, ERBoard outputs machine-readable JSON suitable for CI/CD integration:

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
    "agents_executed": 24,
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

ERBoard generates rich, self-contained, offline HTML dashboards stored in `~/.erboard/reports/<project-name>/`:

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
- **Post-Upgrade Feature Sync**: Run after upgrading ERBoard to instantly upgrade existing review and hiring signals reports with the latest dashboard features, triage filters, and styling enhancements.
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
   - Partitions the repository into chunks of at most **175,000 tokens** along file boundaries to stay comfortably within common provider context windows and per-minute token (TPM) quotas (such as 250k TPM free-tier limits).
3. **Step 3 — Sequential Analysis with Adaptive Rate Pacing (`AdaptiveRatePacer`)**:
   - The single `HiringSignalAgent` (`hiring-signals`) analyzes each chunk sequentially.
   - **Zero-Config Dynamic Pacing**:
     - **Paid Tiers & Local Inference**: Starts optimistically with **0s artificial delay**, streaming chunks back-to-back at full speed.
     - **Free / Rate-Limited Tiers**: If HTTP 429 rate limits occur, dynamically paces requests across a rolling 60s sliding window using provider quota and retry-delay metadata where returned (falling back to a default cooldown window otherwise).
   - Passes previously identified signal summaries forward to subsequent chunks to avoid duplicate findings.
   - Merges findings and summaries across all chunks into a unified dossier.

### Dedicated Report Artifacts (`~/.erboard/reports/<project-name>/`)

When running `--hiring-signals`, ERBoard writes dedicated files separate from the defect review files:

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

Use ERBoard in continuous integration workflows as an automated quality gate:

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

      - name: Run Engineering Review Gate
        # Swap in --vertex-ai, --openrouter --zdr, or a self-hosted --ollama runner as needed
        env:
          ERB_GEMINI_API_KEY: ${{ secrets.ERB_GEMINI_API_KEY }}
        run: |
          uvx --python 3.13 erboard==0.1.0 review . \
            --profile quality \
            --fail-on high \
            --format json \
            --no-confirmation \
            -o erboard-report.json

      - name: Upload Review Artifact
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: engineering-review-report
          path: erboard-report.json
```

---

## Configuration & Environment Variables

ERBoard is configured via CLI arguments and environment variables (loaded automatically from `.env` via `python-dotenv`):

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
| `ERB_OPENROUTER_MODEL` | Model override for OpenRouter. | `cohere/north-mini-code:free` |
| `ERB_OPENROUTER_BASE_URL` | Base API URL for OpenRouter. | `https://openrouter.ai/api/v1` |
| `ERB_OPENROUTER_ZDR` | Enforce OpenRouter Zero Data Retention (`provider.zdr: true`) per request (`1`, `true`, `yes`). Rejects `:free` endpoints. | `false` |
| `ERB_NO_CONFIRMATION` | Skip interactive data privacy confirmation prompt before sending code (`1`, `true`, `yes`). Equivalent to `--no-confirmation`. | `false` |
| `ERB_HOME` | Base user directory override for configuration and report persistence (resolves to `$ERB_HOME/.erboard`). | `~` (`~/.erboard`) |
| `ERB_CHROME_BINARY` | Path or executable name of Chromium/Chrome/Edge binary for headless HTML-to-PDF export. | *Auto-detected* |
| `ERB_OLLAMA_MODEL` | Model override for local Ollama. | `qwen3.5:9b` |
| `ERB_OLLAMA_BASE_URL` | Base API URL for local Ollama service. | `http://localhost:11434` |
| `ERB_OLLAMA_REASONING_EFFORT` | Optional reasoning effort for Ollama (e.g., `none`, `low`, `medium`, `high`). | *None* |

Regional Vertex AI endpoints and recommendation metadata are packaged and installed to `~/.erboard/vertex_locations.json` for interactive region selection and autocompletion.

---

## Contributing and Developing

To report a bug, propose an idea, or contribute a pull request, read [Contributing to ERBoard](https://github.com/kalandkar/erboard/blob/main/CONTRIBUTING.md) first. For local setup, test suites, and technical internals, see [Developing ERBoard](https://github.com/kalandkar/erboard/blob/main/HACKING.md).

For deeper design rationale and common questions, see the [FAQs](https://github.com/kalandkar/erboard/blob/main/docs/faqs.md).

---

## Philosophy & Feedback

**Evidence first, humans in the loop.** ERBoard is designed to give you a sharp, structured head start—whether you are auditing a codebase, gating a CI pipeline, or preparing for a candidate interview—while leaving final architectural judgment and triage where it belongs: with you.

Have a thought, a self-audit benchmark, or a workflow idea? Drop by [GitHub Discussions](https://github.com/kalandkar/erboard/discussions).

---

## License

ERBoard is [MIT licensed](https://github.com/kalandkar/erboard/blob/main/LICENSE.txt).

<p align="center">
  <em>Happy reviewing!</em>
</p>