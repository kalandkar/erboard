<div align="center">

<img src="docs/assets/erboard-icon.svg" alt="ERBoard" width="128" height="128" />

# ERBoard

Evidence-grounded, multi-agent engineering reviews.<br/>
Run repository audits and engineering craft reviews locally or in CI.

[About](#about) · [Installation](#installation) · [Quick Start](#quick-start) · [Contributing](CONTRIBUTING.md) · [Developing](HACKING.md)

</div>

## About

**ERBoard (Engineering Review Board)** is a multi-agent engineering review CLI tool built to evaluate software repositories across production engineering disciplines. Rather than acting as a simple code wrapper or generic prompt assistant, it orchestrates specialized review agents—each focused on a specific discipline—operating on static repository intelligence and structured code evidence.

Specialist findings are consolidated and synthesized by a dedicated synthesis agent to eliminate duplicates, surface cross-cutting architectural themes, and derive actionable priorities. The resulting findings can then be evaluated against deterministic quality gates to enforce engineering standards in local development and continuous integration.

For more details, see [About ERBoard](https://erboard.pages.dev).

---

## Who It's For & How ERBoard Helps

- **Technical Recruiters & Hiring Managers:** Evaluate candidate repositories and take-home assignments in minutes—turning the entire codebase into a structured hiring dossier across **18 engineering craft dimensions**, **4 calibrated evidence states**, and **3 stakeholder lenses** (Executive, Recruiter/Hiring Manager, and Senior Architect), with explicit notes on what to verify in a live interview.
- **Tech Leads & Staff Architects:** Uncover systemic bottlenecks, cross-module coupling, and silent architectural decay that shallow, diff-only bots miss by orchestrating up to **24 domain-specialized agents** across a dependency-aware DAG with **cross-agent deduplication and consensus provenance**.
- **Solo Founders & Startup Engineers:** Ship to production with confidence using an on-demand **24-discipline virtual engineering review board** in your terminal—flagging critical security, reliability, and production-readiness gaps before real users hit them, complete with remediation steps and copy-ready AI fix prompts.
- **DevOps & Platform Engineers:** Enforce reproducible CI/CD quality gates backed by **verifiable repository evidence**, strict JSON schema validation, and deterministic exit codes.
- **Privacy-First & Regulated Teams:** Maintain full control over proprietary source code—run **100% offline with local Ollama models**, or use cloud providers with data-protection controls (**OpenRouter Zero Data Retention** or **Google Cloud Vertex AI**) and automatic secret exclusion.
- **Software Engineers & Job Seekers:** Catch and fix engineering blind spots across security, reliability, and code quality before code reviews or technical interviews—and benchmark portfolio projects to surface **Demonstrated Strengths**, **Potential Signals**, and **Actionable Polish Gaps** with guidance on closing each one.

---

## Key Features

### Multi-Agent Execution & Profiles
- **Dual Review Intents:** Run targeted engineering defect reviews across specialized agents or full-repository craft assessments via `--hiring-signals`.
- **Context-Aware Auto Profile:** Automatically adapts agent selection to repository context and supports multi-profile runs, agent skipping, and layered configuration overrides.

### Evidence Grounding & CI/CD Quality Gates
- **Evidence-Grounded Synthesis:** Ties findings to repository evidence, deduplicates overlapping specialist output, and derives deterministic severity-based priorities.
- **Enforceable Quality Gates:** Fails builds deterministically via `--fail-on` and standardized exit codes for local checks and CI/CD pipelines.

### Providers, Privacy & Offline Portability
- **Flexible Cloud & Local Inference:** Supports Google Gemini, Google Cloud Vertex AI, OpenRouter (including `--zdr`), and local or cloud Ollama models.
- **Privacy Guardrails:** Excludes sensitive credentials automatically, redacts inline secrets locally, prompts for confirmation before sending code interactively, and supports Vertex AI Zero Data Retention and offline local execution.

### Developer UX, Checkpoints & Reports
- **Resumable Runs & Clean Cancellation:** Supports checkpoint recovery, live terminal progress, and clean `Ctrl+C` exits without partial JSON output.
- **Autocomplete & Unified Reporting:** Includes `<Space>` / `<Tab>` shell completions (`bash`, `zsh`, `fish`, `powershell`), structured JSON output, and offline local HTML dashboards.

See the [ERBoard Documentation](https://erboard.pages.dev/docs/) for detailed guides on profiles, quality gates, providers, privacy controls, and dashboards.

---

## How ERBoard Fits Alongside Other Tools

| Tool Category | Best Used For | Where ERBoard Complements It |
| :--- | :--- | :--- |
| **Linters & SAST** *(Ruff, ESLint, Semgrep)* | Millisecond syntax, formatting, and deterministic AST rules on every save. | Catches cross-file architectural coupling, reliability gaps, and design issues that AST rules cannot express. |
| **PR-Diff Review Bots** | Fast line-by-line feedback on small pull-request diffs inside GitHub/GitLab. | Audits the *entire* repository holistically across up to 24 engineering disciplines—locally, offline, or in CI without SaaS lock-in. |
| **Ad-Hoc Frontier Chats** | Interactive exploration and quick one-off code questions. | Enforces scoped evidence grounding, validated JSON schemas, deduplicated priorities, resumable checkpoints, and deterministic CI exit codes. |

---

## Installation

Install ERBoard with our standalone installers:

```bash
# On Linux and macOS
curl -fsSL https://raw.githubusercontent.com/kalandkar/erboard/main/install.sh | bash
```

```powershell
# On Windows
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1 | iex"
```

Or, from PyPI:
```bash
# With uv
uv tool install --python 3.13 erboard
```

```bash
# Or pipx.
pipx install erboard
```

Run without installation (using `uvx`):
```bash
uvx --python 3.13 erboard review .
```

See the [installation documentation](https://erboard.pages.dev/docs/installation/) for details, prerequisites, and uninstallation steps, or [Developing ERBoard](HACKING.md) for contributor source setups.

---

## Quick Start

```bash
# Setup API key and default provider
erboard setup
```

```bash
# Run a context-aware engineering defect review
erboard review .
```

```bash
# Run a security-focused review with high criticality
erboard review . --profile security --fail-on high
```

```bash
# Run an isolated 18-dimension craft assessment
erboard review . --hiring-signals
```

```bash
# Open the offline HTML5 report dashboard
erboard dashboard .
```

See the [Quick Start](https://erboard.pages.dev/docs/quick-start/) guide for non-interactive CI setup, model selection, and report triage workflows.

---

## Documentation

See the [documentation](https://erboard.pages.dev/docs/) on the ERBoard website for CLI options, providers and privacy, review profiles, CI/CD integration, dashboards, and FAQs.

For repository architecture diagrams and internal design specifications, see [Architecture & Internals](docs/README.md).

---

## Contributing and Developing

To report a bug, propose an idea, or submit a pull request, read [Contributing to ERBoard](CONTRIBUTING.md) first. For local development setup, test suites, and codebase structure, see [Developing ERBoard](HACKING.md) and the [FAQs](https://erboard.pages.dev/docs/faqs/).

---

## Philosophy & Feedback

**Evidence first, humans in the loop.** ERBoard is designed to give you a sharp, structured head start—whether you are auditing a codebase, gating a CI pipeline, or preparing for a candidate interview—while leaving final architectural judgment and triage where it belongs: with you.

Have a thought, a self-audit benchmark, or an idea? Drop by [GitHub Discussions](https://github.com/kalandkar/erboard/discussions).

---

## License

ERBoard is [MIT licensed](LICENSE.txt).

<p align="center"><em>Happy reviewing!</em></p>
