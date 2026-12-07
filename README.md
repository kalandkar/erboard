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

## Highlights

- Audits entire repositories with [specialized engineering agents](https://erboard.pages.dev/docs/agents-and-profiles/).
- Evaluates [engineering craft and hiring signals](https://erboard.pages.dev/docs/hiring-signals/) in one pass.
- Grounds findings in verifiable code citations and deterministic priorities.
- Enforces [CI/CD quality gates](https://erboard.pages.dev/docs/ci-cd/) with JSON output and exit codes.
- Supports [cloud, ZDR, and offline local models](https://erboard.pages.dev/docs/providers-and-models/).
- Protects private code with secret redaction and untrusted-repo isolation.
- Resumes interrupted runs from local disk checkpoints.
- Generates [offline HTML5 dashboards](https://erboard.pages.dev/docs/dashboards/) with triage, diffs, and PDF export.
- Includes shell autocomplete for Bash, Zsh, Fish, and PowerShell.
- Supports Linux, macOS, and Windows.

---

## Installation

Install ERBoard from PyPI:

```bash
# With uv
uv tool install --python 3.13 erboard
```

```bash
# Or pipx
pipx install erboard
```

Run without installation (using `uvx`):

```bash
uvx --python 3.13 erboard review .
```

Or install with our standalone shell installers:

```bash
# On Linux and macOS
curl -fsSL https://raw.githubusercontent.com/kalandkar/erboard/main/install.sh | bash
```

```powershell
# On Windows
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kalandkar/erboard/main/install.ps1 | iex"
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
