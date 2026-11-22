
## Frequently Asked Questions

<details>
<summary><strong>Why use <code>erboard review</code> instead of directly prompting the latest frontier models?</strong></summary>
<br/>

ERBoard does not compete with frontier models—it **wraps them** (Gemini, Vertex AI, OpenRouter, or local Ollama) in deterministic engineering guardrails that raw ad-hoc prompting cannot guarantee:

1. **Eliminates Single-Prompt Attention Dilution:** Asking one prompt to simultaneously audit architecture, security, reliability, caching, testing, and DevOps causes models to skim and miss cross-module risks. ERBoard runs a topological DAG (`repository-analyst` → up to 23 domain-focused specialists with scoped `EvidencePolicy` slices → `ReviewSynthesisAgent`), giving each discipline dedicated context and boundaries.
2. **Enforces Verifiable Evidence Grounding:** Direct chats routinely hallucinate file paths, cite stale lines, or drift in format. ERBoard hashes exact code slices into `ev-...` evidence IDs, coerces raw file paths back to registered evidence, enforces strict Pydantic v2 schemas with self-healing JSON retries, and rejects out-of-scope or ungrounded claims via `FindingValidator` and `SynthesisValidator`.
3. **Deduplicates & Prioritizes Deterministically:** `ReviewSynthesisAgent` collapses overlapping observations across specialists into single consensus findings (preserving provenance), and ERBoard derives `P0–P3` priorities deterministically from a `Severity × Confidence` matrix rather than arbitrary LLM guesses.
4. **Built for Real Workflows & CI/CD:** Out of the box, you get automatic secret exclusion (`.env`, `*.pem`, `*.key`, `id_rsa*`), deterministic `--fail-on` exit codes (`0`/`1`/`2`/`130`), pure JSON `stdout`, disk checkpoints (automatic resume / `--fresh`), zero-config rate pacing (`AdaptiveRatePacer`), and offline HTML5 dashboards with triage persistence and run-over-run delta diffs.

</details>

<details>
<summary><strong>Why 24 defect agents and 1 hiring-signals agent? Why not add more—do they cover all software engineering concerns?</strong></summary>
<br/>

ERBoard's **25-agent roster** (1 foundation `repository-analyst` + 23 defect specialists + 1 isolated `hiring-signals` engine) is intentionally curated around **signal-to-noise ratio, token economics, and two opposite context strategies**:

- **Why 24 defect agents—and not 40+ hyper-granular ones:** Every additional specialist requires its own LLM call and evidence slice. Spawning dozens of narrow agents bloats token usage, triggers API rate limits, and generates noisy, conflicting advice. Even within the 24 defect agents, `--profile auto` statically detects your repository's archetypes (`cli`, `service`, `worker`, `frontend`, `library`, `tooling`) and conditional signals so only the relevant subset runs.
- **Broad coverage inside the existing prompts:** Several concerns that look missing from the agent names alone are already audited inside existing specialists—including **cost optimization** (`infrastructure-cost`), **WCAG/ARIA accessibility & web performance** (`frontend-engineering`), **release management & rollback safety** (`devops` and `production-readiness`), **startup config validation** (`production-readiness`), **local dev onboarding** (`developer-experience`), and **AI/ML Ops & evals** (`ai-llm-engineering`).
- **Deliberate current boundaries:** To stay lean and technology-neutral, ERBoard's defect agents do **not** currently attempt deep audits of multi-file Infrastructure as Code (Terraform modules, Helm charts, IAM policies), legal/regulatory data privacy compliance (GDPR/CCPA deletion cascades, PII governance), SPDX open-source license auditing, internationalization (`i18n`/`l10n`), or formal disaster recovery (`RTO`/`RPO`/PITR).
- **Why only 1 `hiring-signals` agent instead of 18 separate agents:** Defect hunting needs *breadth* across narrow 12–24 file slices (`EvidenceSelector`). Hiring craft evaluation requires *depth* across **100% of the repository** (`context.md` chunked at ≤ 175k tokens along file boundaries). Launching 18 separate agents over a full repository dump would transmit the entire codebase 18 times (`18x` token cost and severe rate-limit waits). Consolidating all 18 dimensions into one unified chunked engine (`HiringSignalAgent`) delivers full-repository coverage at **`1x` token cost**.

</details>

<details>
<summary><strong>Why 18 disciplines for Hiring Signals?</strong></summary>
<br/>

Bug counts alone do not tell a hiring panel whether a candidate writes maintainable, production-grade software. The **18 Hiring Signals dimensions** capture the full spectrum of engineering craft evaluated by both **technical interviewers** and **non-technical hiring stakeholders**:

- **17 Universal Engineering & Craft Dimensions:** Code craft & professionalism, repository hygiene, architecture & technical decision-making, testing discipline, tooling/DevEx, CI/CD & delivery maturity, reliability & operational readiness, security & privacy maturity, documentation & technical communication, API/integration design, data & messaging, performance & resource efficiency, product thinking, collaboration signals, ownership & judgment, portfolio completeness, and evidence traceability.
- **1 Adaptive Dimension (#18 — Project-Specific Signals):** Dynamically tailors craft expectations to the repository's detected archetype (for example, CLI ergonomics for a `cli` tool vs. service resilience for a `service` or UI architecture for a `frontend`).
- **Calibrated Evidence States (No Subjective Hire/No-Hire Verdicts):** Every signal is classified into **Demonstrated Strengths**, **Potential Signals**, **Actionable Polish Gaps**, or **Unknowns**—and synthesized into **3 stakeholder lenses** (Executive Brief, Recruiter/Hiring Manager, and Senior Architect)—so static source code is never over-claimed into areas it cannot prove (like live production traffic or team rituals).

</details>

<details>
<summary><strong>Are ERBoard's reviews deterministic—and does it replace linters or human reviewers?</strong></summary>
<br/>

- **Deterministic guardrails, probabilistic reasoning:** LLM-generated observations are inherently probabilistic; no AI reviewer can guarantee identical prose across runs. What **is** deterministic in ERBoard is the engineering envelope around the model: static repository & archetype detection, `ev-...` evidence registration, schema/category validation, `Severity × Confidence` → `P0–P3` priority calculation, and `--fail-on` CI policy gate exit codes.
- **Complements—never replaces—linters and humans:** Keep fast static tools (Ruff, ESLint, TypeScript, Semgrep) for syntax, formatting, and AST rules. Use ERBoard for cross-file architectural, reliability, security, and craft review—with humans owning final triage (`Open`, `In Progress`, `Acknowledged`, `False Positive`) and merge decisions.

</details>

<details>
<summary><strong>Does ERBoard send my private source code or secrets to third-party servers?</strong></summary>
<br/>

You control exactly where your code goes:

- **Automatic Secret Exclusion:** Sensitive credential files (`.env`, `.env.*` except safe templates like `.env.example`, `*.pem`, `*.key`, `id_rsa*`, `credentials.json`, `.aws/`, `.ssh/`) are excluded locally before any prompt or context dump is built.
- **Explicit Interactive Consent:** In interactive terminals, `erboard review` displays a provider-specific Data Privacy & Processing Notice and requires explicit confirmation before making any LLM call (skip in CI via `-y` / `--no-confirmation`).
- **Zero-Cloud & Zero-Data-Retention Options:** Run **100% locally and offline via `--ollama`**, use **Google Cloud Vertex AI (`--vertex-ai`)** with project-level ZDR controls, or enforce per-request **OpenRouter Zero Data Retention (`--openrouter --zdr`)**, which automatically blocks `:free` endpoints.

</details>

<details>
<summary><strong>Why build a custom multi-agent engine instead of using LangChain, LangGraph, or CrewAI?</strong></summary>
<br/>

ERBoard is built from scratch in Python directly on top of official client SDKs (`google-genai`, `openai`, and Ollama REST) and **Pydantic v2**. Avoiding heavy third-party orchestration frameworks keeps CLI startup fast, eliminates opaque middleware abstractions, and gives ERBoard exact control over its topological DAG scheduler, scoped `EvidencePolicy` slicing, self-healing JSON retries, incremental disk checkpoints, and zero-config rate pacing. See [Custom Multi-Agent Orchestration & Agentic Design](docs/agentic-architecture.md) for the internals.

</details>
