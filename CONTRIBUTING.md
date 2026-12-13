# Contributing to ERBoard

This guide outlines the workflow and standards for contributing to ERBoard—whether opening a **Discussion**, reporting a **bug**, or submitting a **Pull Request**. For local environment setup, debugging flags, and module internals, see [Developing ERBoard](HACKING.md).

> [!NOTE]
> ERBoard is maintained in personal free time. Expecting a maintainer to spend personal hours reproducing bugs, triaging requests, and reviewing code requires mutual respect—please spend a few minutes reading this document. Thank you.

---

## The Core Rule: Understand Your Code

**Every contributor must understand the code they submit.** If you cannot explain what your changes do in your own words and how they interact with the greater system without relying on an AI tool to answer for you, do not contribute to this project.

Using AI coding assistants to explore the repository, draft implementations, or write tests is completely acceptable—provided you inspect every edge case, run the verification suite, and take full accountability for the result. Submitting unverified, raw LLM output without that understanding is not permitted. Be sure to read the [AI Usage Policy](AI_POLICY.md).

---

## AI Usage

The ERBoard project has strict rules for AI usage. Please see
the [AI Usage Policy](AI_POLICY.md). **This is very important.**

---

## Contribution Workflow

ERBoard uses a 4-step contribution pipeline enforced by GitHub Actions:

1. **Start in GitHub Discussions (Direct Issue Creation Is Restricted):**
   - Non-maintainers cannot open GitHub Issues directly.
   - Report reproducible bugs in **Issue Triage**, propose ideas in **Feature Requests, Ideas**, and share self-reviews in **Self-Audits & Benchmarks**.
   - Write in your own human words and follow the [AI Usage Policy](AI_POLICY.md).
2. **Maintainer Converts Confirmed Discussions to Issues:**
   - Once a bug is reproduced or a feature design is agreed upon in Discussions, the maintainer converts it into an official GitHub Issue. Every open Issue in this repository is ready to be worked on.
3. **Request Contributor Approval (`!approve`):**
   - Before submitting your first Pull Request, open an **[Approval Request](https://github.com/kalandkar/erboard/discussions/new?category=approval-request)** in GitHub Discussions following the form template.
   - Link the target Issue, keep the summary concise, and write your implementation plan **in your own voice** (do not use AI to draft this post).
   - Once a maintainer comments `!approve`, your handle is added to [`.github/CONTRIBUTORS.td`](.github/CONTRIBUTORS.td) and you may submit Pull Requests.

   Open-source collaboration relies on trust. Because modern AI tools make it effortless to generate plausible-looking code that hides subtle defects, ERBoard cannot operate on trust-by-default; any Pull Request opened without prior approval is closed automatically.

4. **Submit Your Pull Request:**
   - **Pull Requests are only accepted from approved contributors for approved Issues.** Even with AI assistance, you may only submit Pull Requests for maintainer-approved Issues after receiving contributor approval in [`.github/CONTRIBUTORS.td`](.github/CONTRIBUTORS.td) (see [AI_POLICY.md](AI_POLICY.md)).
   - Unapproved authors or PRs that do not link an open Issue (`Fixes #<number>`) are **closed automatically** by `github-actions[bot]`.

### Blocking Policy

Contributors who repeatedly ignore these guidelines or submit unverified AI-generated churn will be **blocked** (`!block`). Blocking adds your username (`-username`) to the public blocklist in [`.github/CONTRIBUTORS.td`](.github/CONTRIBUTORS.td), causing automation to close all future submissions on this repository—and allowing other projects that trust ERBoard's blocklist to filter out bad actors automatically.

---

## Quick Guide

### Contributing Code

Every open Issue in the tracker is vetted and ready to implement. Pick an open Issue (check for the [`contributor friendly`](https://github.com/kalandkar/erboard/issues?q=is%3Aissue+is%3Aopen+label%3A%22contributor+friendly%22) label if you are new to the codebase), request approval in Discussions if it is your first PR, and ask questions directly on the Issue if you need clarification.

### Reporting a Bug

Before opening a new thread, check the [ERBoard FAQs](https://erboard.pages.dev/docs/faqs/) and [Q&A](https://github.com/kalandkar/erboard/discussions/categories/q-a), and search both open and closed [Issues](https://github.com/kalandkar/erboard/issues) and [Discussions](https://github.com/kalandkar/erboard/discussions)—your issue may already be answered, tracked, or fixed.

> [!NOTE]
> If an open Issue or Discussion already describes your bug, **do not post `"+1"` or `"me too"` comments unless you have new diagnostic details to add.** Every comment triggers email notifications for all subscribers on the thread. Use the **upvote button** or **emoji reactions** to signal agreement without creating notification noise.

If no existing report matches, open a discussion in **[Issue Triage](https://github.com/kalandkar/erboard/discussions/new?category=issue-triage)** and complete all required fields (Issue Description, Expected/Actual behavior, reproduction steps, `erboard version`, OS/shell, and LLM provider); terminal logs (`erboard logs . --copy .`) plus a screenshot or screencast are strongly recommended when applicable.

> [!WARNING]
> **Never submit bug reports under Q&A or Feature Requests.** Those categories omit required environment and reproduction fields, forcing maintainers to request system details manually or close the post. Always use **Issue Triage** for bugs.

### Proposing a Feature

Search existing Issues and Discussions first. If your proposal is new, start a discussion in **[Feature Requests, Ideas](https://github.com/kalandkar/erboard/discussions/new?category=feature-requests-ideas)**.

### Sharing Code You Already Wrote Without an Issue

1. If an approved Issue already exists for the change, request contributor approval and link the Issue before opening a Pull Request.
2. If no Issue exists yet, open a Discussion in **Feature Requests, Ideas** and link to your branch so the design can be reviewed first. Opening an unapproved Pull Request without a linked Issue will result in automatic closure.

### Asking a General Question

For usage, configuration, or workflow questions that are neither bugs nor feature proposals, open a discussion in **[Q&A](https://github.com/kalandkar/erboard/discussions/new?category=q-a)**.

> [!NOTE]
> Pick the right Discussion category before posting: **Issue Triage** for unexpected behavior or errors, **Feature Requests, Ideas** for new capabilities, and **Q&A** strictly for general questions.

---

## General Patterns

### Issues Are Actionable

The ERBoard [issue tracker](https://github.com/kalandkar/erboard/issues) holds only vetted, actionable tasks—not open-ended brainstorming or unconfirmed bug reports. Once a GitHub Discussion reaches a clear, reproducible problem statement or agreed design, a maintainer converts it into an Issue. Because of this filter, **every open Issue is ready to be worked on.**

### Pull Requests Implement an Approved Issue

Every Pull Request must resolve a maintainer-approved Issue (`Fixes #<number>`). Unapproved Pull Requests or PRs targeting unapproved topics are closed automatically.

> [!NOTE]
> **Pull Requests are for reviewing finished, approved implementations—not for brainstorming feature designs.** Do not open WIP or draft Pull Requests to pitch an unapproved feature; start a Discussion and link your branch instead.

---

## Self-Audit & Dogfooding Policy

Testing **ERBoard** on its own codebase is encouraged, but raw LLM outputs must never be dumped into the issue tracker:

1. **Use the `Self-Audits & Benchmarks` Category:** Never submit `erboard`-generated findings in `Issue Triage`.
2. **Verify Manually Instead of Pasting Raw Output:** Do not copy-paste raw `Copy as Issue` output without personally inspecting the cited `file:line_start-line_end` lines and explaining in your own words how the defect occurs.
3. **`P0` / `P1` Cutoff:** Only verified `P0` (`CRITICAL`) or `P1` (`HIGH`) defects qualify for promotion to GitHub Issues. `P2`/`P3` stylistic suggestions and `--hiring-signals` polish gaps are not accepted as bug reports.
4. **False Positives Become Calibration Bugs:** If `erboard` flags a non-existent issue on itself, report it in `Self-Audits & Benchmarks` as a **False Positive** along with your exact `--provider` and `--model` flags so agent prompt precision can be improved.

---

## Architectural Guardrails

Every PR is reviewed against five core invariants:

1. **Zero Heavy Agent Frameworks:** ERBoard is built from scratch in Python using official SDKs (`google-genai`, `openai`, and Ollama REST) and `Pydantic v2`. Do not introduce third-party orchestration libraries such as LangChain, LangGraph, CrewAI, or AutoGen.
2. **Python `>= 3.13` & Strict Typing:** Use modern Python 3.13+ syntax and type annotations (`str | None`, `Self`, `ConfigDict(frozen=True)`). All code must pass `ruff check` and `ruff format --check` with zero warnings.
3. **Strict Evidence Grounding (`ev-...`) & Validator Boundaries:**
   - Every finding must map to a registered `ev-...` evidence ID with 1-based line citations (`line_start`–`line_end`).
   - Specialist agents may only emit findings matching their declared `allowed_finding_categories` (`FindingValidator`).
   - Synthesis (`ReviewSynthesisAgent`) must never invent evidence IDs, drop source findings silently, or inflate severity/confidence (`SynthesisValidator`).
4. **CLI & CI/CD Contract Purity:**
   - `--format json` must emit **100% valid, parseable JSON to `stdout`**—even when `--debug` is enabled or a partial specialist failure occurs. All progress bars, warnings, and diagnostics must go to `stderr`.
   - Exit codes must remain deterministic: `0` (pass), `1` (`--fail-on` quality gate breached), `2` (invalid CLI args/config before any wire call), and `130` (`SIGINT` / `Ctrl+C` cancellation).
5. **100% Offline Dashboards (Zero CDN) & Secret Safety:**
   - Dashboard templates (`report.html`, `hiring-signals-report.html`, `style.css`, `portfolio.css`, `main.js`, `portfolio.js`) must work completely offline with **zero external CDN links, external fonts, or remote scripts**.
   - Never weaken secret exclusion filters in `scanner.py` or `context_dump.py` (`.env`, `*.pem`, `*.key`, `id_rsa*`, `credentials.json`, etc.).

---

## Pull Request Checklist

Before submitting your Pull Request, verify that:

- [ ] Your GitHub handle is listed in [`.github/CONTRIBUTORS.td`](.github/CONTRIBUTORS.td).
- [ ] The PR description links an open Issue (`Fixes #<number>`).
- [ ] All AI assistance is disclosed in the PR description, and you can explain in your own words what your changes do and how they interact with the rest of the ERBoard system without relying on AI tools.
- [ ] A screenshot or screencast demonstrating the terminal output, test run, or dashboard UI behavior is attached to the PR description.
- [ ] `uv run ruff check .` and `uv run ruff format --check .` pass with zero errors.
- [ ] `uv run pytest -q -p no:randomly --ignore=tests/integration --ignore=tests/e2e` passes 100%.
- [ ] `uv run pytest -m "(integration or e2e) and not live_llm" -n auto` passes if you touched CLI, HTTP wire, reporting, or installer code (browser E2E tests require running `uv run playwright install chromium` once locally; see [HACKING.md](HACKING.md)).
- [ ] Documentation (`README.md`, `docs/`) is updated if any user-facing flags, environment variables, or workflows changed.

---

## License

By contributing to ERBoard, you agree that your contributions will be licensed under the [MIT License](LICENSE.txt).