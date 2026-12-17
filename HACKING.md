# Developing ERBoard

This document describes the technical details behind ERBoard's development. If you'd like to open any pull requests or would like to implement new features into ERBoard, please make sure to read our ["Contributing to ERBoard"](CONTRIBUTING.md) document first.

## Local Development Setup

To start development on ERBoard, clone the Git repository and set up an isolated Python `3.13+` environment using [`uv`](https://docs.astral.sh/uv/):

```shell
git clone https://github.com/kalandkar/erboard.git
cd erboard
uv sync --group dev
```

> [!NOTE]
> ERBoard strictly requires **Python 3.13 or newer** (`.python-version` is pinned to `3.13`). If Python 3.13 is not installed on your system, run `uv python install 3.13` before `uv sync --group dev`.

You can run commands inside the project environment via `uv run`, or link your local checkout globally in **editable mode** so changes in `src/erboard/` take effect immediately across your shell:

```shell
uv tool install --reinstall --editable .
```

Common development commands:

| Command | Description |
| :--- | :--- |
| `uv run erboard version` | Verifies CLI installation and package version consistency |
| `uv run erboard doctor` | Runs offline environment, storage, auth, and shell completion diagnostics |
| `uv run erboard review . --debug` | Runs a review with full diagnostic telemetry emitted to `stderr` |
| `uv run erboard dashboard . --refresh-ui` | Rebuilds dashboard HTML/CSS/JS/JSON assets from templates at zero token cost |
| `uv run ruff check .` | Runs Ruff static lint checks across `src/` and `tests/` |
| `uv run ruff format --check .` | Verifies code formatting compliance |
| `uv run pytest -q -p no:randomly --ignore=tests/integration --ignore=tests/e2e` | Runs the fast deterministic unit and contract test suite |

## Extra Dependencies

### Browser E2E & PDF Export Testing (All Platforms)

Running browser-based dashboard E2E tests and Playwright PDF rendering requires headless Chromium:

```shell
uv run playwright install --with-deps chromium
```

### Linux & macOS

- **Git**: Required on `PATH` for repository scanning and `git blame -w` contributor attribution tests.
- **Shell Autocomplete Testing**: Testing `bash`, `zsh`, or `fish` completion installation in `tests/e2e/test_install_and_completion.py` uses isolated `tmp_path` home directories and requires no global shell modifications.

### Windows

- **PowerShell**: PowerShell 5.1+ or PowerShell 7+ (`pwsh`) is required for `install.ps1`, `uninstall.ps1`, and native PowerShell `<Tab>` / `<Space>` completions.
- **PowerShell Completion Testing**: `tests/test_completion.py` and `tests/e2e/test_install_ps1.py` validate PowerShell completion script generation, AST syntax, `Test-ERBoardSpaceTrigger` behavior (when `pwsh` is available), and sandboxed profile installation/cleanup.
- **PSScriptAnalyzer (Optional)**: If installed, `tests/e2e/test_install_ps1.py` runs static analysis on PowerShell installer scripts.

### Local Inference (Optional)

- **[Ollama](https://ollama.ai/)**: Running `http://localhost:11434` (e.g., `ollama pull qwen3.5:9b`) enables manual offline testing without cloud API keys. Automated unit, integration, and E2E tests use `MockLLMProvider` and loopback HTTP servers and do not require Ollama or cloud keys.

## Logging & Debugging

ERBoard separates machine-readable output from diagnostic logs:

- **`stdout` Purity**: Structured outputs (`--format json`, `erboard analyze`, `erboard evidence`) are written exclusively to `stdout`. Never print debug messages, crash footers, or progress banners to `stdout`.
- **`stderr` Diagnostics (`--debug`)**: Passing `--debug` (e.g., `uv run erboard review . --debug`) emits provider latency, HTTP retry/rate-pacer events (`AdaptiveRatePacer`), checkpoint hydration logs, and Ollama `<think>` reasoning traces to `stderr`, and upgrades the active session's file log level to `DEBUG`.
- **Persistent JSONL Logs**: Every command execution (except lightweight meta commands such as `version`, `doctor`, `completion`, `_complete`, `logs`, and `--help`) automatically writes a flush-per-line JSONL diagnostic log under `~/.erboard/logs/<project-slug>-<hash>/` (or `~/.erboard/logs/_global/` for global commands like `setup` and `models`). Active running sessions maintain a 0-byte PID marker under `~/.erboard/logs/_live/`.
- **Automatic Secret Redaction & Privacy Scrubbing**: All log records are passed through `secret_redactor.py` (`redact_secrets()`) and home-directory scrubbing (`~`) before hitting disk, so logs are safe to share in bug reports.
- **Logging Environment Variables**: Configure via `ERB_LOG_LEVEL` (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `OFF`), `ERB_LOG_MAX_FILES` (default `30`, clamped to `[1, 1000]`), and `ERB_LOG_FILE` (explicit path override for CI artifacts).
- **Browsing, Copying & Live-Tailing Logs**:
  - `erboard logs` / `erboard logs .`: Launch interactive project/session picker and pager with post-pager copy/raw/reopen actions (outputs a plain newest-first list when piped/non-TTY).
  - `erboard logs . --copy .`: Safely copy the latest redacted `.jsonl` log to `./` without overwriting existing files.
  - `erboard logs --path`: Print the path to the newest log file.
  - `erboard logs . -f`: Follow a live running session in real time via `_live/*.pid<PID>` markers (supports `--raw`, `--level`, `--agent`).
- **Checkpoints & State**: Incremental review state is persisted under `~/.erboard/reports/<project>/checkpoint.json` (and `hiring_signals_checkpoint.json` for `--hiring-signals`). Reviews resume automatically from existing checkpoints by default; pass `--fresh` to discard an existing checkpoint and start over.

## Linting & Formatting

ERBoard enforces formatting and lint rules with [Ruff](https://docs.astral.sh/ruff/) in CI (`.github/workflows/tests.yml`). Run both checks before committing:

```shell
uv run ruff check .
uv run ruff format --check .
```

To auto-format and apply safe lint fixes:

```shell
uv run ruff format .
uv run ruff check --fix .
```

If you modify `install.sh` or `uninstall.sh`, verify POSIX/Bash syntax locally:

```shell
bash -n install.sh uninstall.sh
```

## Testing & Verification Tiers

ERBoard uses a **three-tier test architecture** (`tests/`, see [`tests/README.md`](tests/README.md)) plus an optional Live LLM Evaluation tier. Standard PRs never require paid LLM API keys—all unit, integration, and browser E2E tests run deterministically offline.

### 1. Tier 1: Unit & Contract Tests (Fast — Seconds)

Tests pure domain logic, Pydantic v2 schemas, static analyzers, agent category contracts, and CLI flags using `MockLLMProvider`:

```shell
uv run pytest -q -p no:randomly --ignore=tests/integration --ignore=tests/e2e
```

With coverage reporting:

```shell
uv run pytest --cov=erboard -p no:randomly --ignore=tests/integration --ignore=tests/e2e
```

### 2. Tier 2: Integration Tests

Exercises real loopback HTTP servers (`127.0.0.1:0` via `FakeLLMServer` and `ManagedDashboardServer`), retry/fallback mechanics, format healing, dashboard server REST API, and full review pipeline without internal patching:

```shell
uv run pytest tests/integration -v
```

### 3. Tier 3: End-to-End (E2E) & Browser Tests

Exercises full black-box CLI subprocess execution (`SIGINT` cancellation and `stdout` purity), real `git blame -w` repositories, installer/completion scripts, and headless Chromium via Playwright (`e2e_browser`):

```shell
# CLI subprocess & installation E2E tests
uv run pytest tests/e2e -m "not e2e_browser and not live_llm" -v

# Browser UI E2E tests (requires Playwright Chromium)
uv run pytest tests/e2e/test_dashboard_browser.py -m e2e_browser -v

# Combined Tier 2 Integration + Tier 3 E2E suite in parallel
uv run pytest -m "(integration or e2e) and not live_llm" -n auto
```

> [!IMPORTANT]
> **Test Isolation Rule:** Integration and E2E tests must never read or mutate a developer's real `~/.erboard` directory. Always sandbox `HOME` and `ERB_HOME` using pytest's `tmp_path` fixture and bind test HTTP servers to ephemeral port `0` (`127.0.0.1:0`).

### Optional: Live LLM Evaluation (Optional / On-Demand)

Validates planted-defect recall and schema compliance against live model endpoints:

```shell
uv run pytest tests/e2e/test_live_eval.py -m live_llm --verbose
```

## Component-Specific Development Guides

### Modifying Specialist Agents (`src/erboard/agents/`)

ERBoard's ecosystem—including `--profile auto` archetype mapping (`agent_config.json`), topological scheduling, cross-agent synthesis, and dashboard discipline scorecards—is built around a **curated, fixed set of 25 agents**.

- **New Agents (Maintainer-Only):** External Pull Requests adding new specialist agents are **not accepted**. Propose new discipline ideas in **GitHub Discussions (`Feature Requests, Ideas`)**.
- **Improving Existing Agents:** Each specialist lives in `src/erboard/agents/<agent_name>/` with `agent.py`, `prompt.py`, and `__init__.py`.
  - Prompts must remain **technology-neutral** (do not hardcode Python-only or AWS-only assumptions into general engineering disciplines), require concrete `ev-...` line citations, and respect boundaries with adjacent agents.
  - Changes must pass all contract tests in `tests/agents/` verifying `AgentRegistry` registration, `EvidencePolicy` limits (`max_files`, `source_roles`), `FindingValidator` category isolation, and provider independence (no direct SDK imports inside agent modules).

### Static Repository Intelligence (`src/erboard/repository/`)

- Application context detection (`application_context.py`) is **100% deterministic** (no LLM calls).
- New framework, language, or lockfile detectors must require positive structural evidence (e.g., actual worker/frontend structure rather than an unused dependency in a manifest) and include both positive and negative fixture tests in `tests/repository/`.

### HTML Dashboards & `docs.json` (`src/erboard/reporting/`)

- Dashboard templates (`report.html`, `hiring-signals-report.html`, `style.css`, `portfolio.css`, `main.js`, `portfolio.js`) must remain **100% offline** with zero external CDN links or remote scripts.
- If you add or rename any `data-doc-key="..."` info modal trigger (`ⓘ`) in `report.html` or `hiring-signals-report.html`, you **must** add the matching entry in `src/erboard/reporting/templates/docs.json` (`test_all_doc_keys_in_html_dashboards_match_docs_json` enforces this).
- Verify UI changes in **Dark Mode**, **Light Mode**, and **Print / Export as PDF (`@media print`)**.
- Preview template changes on an existing project report without running an LLM review (`0` tokens):
  ```shell
  uv run erboard dashboard . --refresh-ui
  ```

### Installer & Shell Autocomplete Scripts

- Changes to `install.sh`, `uninstall.sh`, or `src/erboard/completion.py` (`bash`, `zsh`, `fish`, `powershell`) must pass `tests/e2e/test_install_and_completion.py` and `tests/test_completion.py`.
- Changes to `install.ps1`, `uninstall.ps1`, or PowerShell completion must pass `tests/e2e/test_install_ps1.py`.


## Project Structure


```text
erboard/
├── src/erboard/
│   ├── agents/               # 25 review agents, registry, runner
│   │   ├── repository_analyst/
│   │   ├── architecture/
│   │   ├── security/
│   │   ├── code_quality/
│   │   └── ...
│   ├── cli.py                # Typer CLI entrypoint and commands
│   ├── completion.py         # Zero-latency terminal autocomplete (bash, zsh, fish, powershell)
│   ├── context/              # Context assembly for agent execution
│   ├── core/                 # Findings, priorities, severities, agent contracts
│   ├── doctor.py             # Offline environment, storage, auth, and shell diagnostics
│   ├── evidence/             # Evidence selector and models
│   ├── llm/                  # Providers (Gemini, Vertex AI, OpenRouter, Ollama) and factories
│   ├── logging.py            # Structured JSONL logging engine, _live/ PID markers, redaction, pruning
│   ├── logs_viewer.py        # Interactive log browser, pager, safe copy, and -f live follower
│   ├── policy/               # Quality gates, thresholds, and policy evaluation
│   ├── progress.py           # Rich live terminal progress reporting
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

