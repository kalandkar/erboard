<div align="center">

# AI Engineering Skills Alignment

**How ERBoard (Engineering Review Board) Implements the Modern AI Engineering Toolkit**  

![Pillar 01: AI Applications](https://img.shields.io/badge/Pillar_01-Building_%26_Deploying_AI_Apps-10b981?style=for-the-badge)
![Pillar 02: SWE Fundamentals](https://img.shields.io/badge/Pillar_02-Software_Engineering_Fundamentals-3b82f6?style=for-the-badge)
![Pillar 03: Coding Agents](https://img.shields.io/badge/Pillar_03-Using_Coding_Agents-8b5cf6?style=for-the-badge)
![Pillar 04: Shaping the Build](https://img.shields.io/badge/Pillar_04-Shaping_the_Build-f59e0b?style=for-the-badge)

</div>

---

## Executive Overview

**ERBoard (Engineering Review Board)** is engineered around a core principle of production AI systems: **building deterministic, reliable software around inherently probabilistic LLM components.** Rather than treating Large Language Models as infallible black boxes or wrapping them in opaque third-party agent frameworks, ERBoard combines **deterministic static analysis**, **purpose-built multi-agent orchestration**, **self-healing structured output pipelines**, and **production reliability engineering** to turn non-deterministic LLM generations into reproducible, auditable engineering reviews.

### Four-Pillar Alignment Summary

| AI Engineering Pillar | Core Engineering Focus | How ERBoard Implements It | Primary Codebase Modules |
| :--- | :--- | :--- | :--- |
| **01. Building & Deploying AI Applications** | Reliable systems from unpredictable LLMs, context grounding, agentic workflows, guardrails, and production telemetry | Custom topological multi-agent DAG, intent-specific context grounding, Pydantic v2 self-healing schemas, deterministic `P0–P3` priority matrices, and adaptive rate pacing | `src/erboard/review/`, `src/erboard/agents/`, `src/erboard/llm/`, `src/erboard/evidence/`, `src/erboard/synthesis/` |
| **02. Software Engineering Fundamentals** | Full-stack/CLI architecture, data management, security, resilience, and testing | Python `>= 3.13` modular package, layered `.env` & JSON config resolution, atomic checkpointing, secret exclusion, offline HTML5/JS dashboards, and 4-layer `pytest` verification | `src/erboard/cli.py`, `src/erboard/reporting/`, `src/erboard/policy/`, `tests/` |
| **03. Using Coding Agents** | Directing workflows, enabling agent autonomy, reviewing outputs, and verifying agentic changes | Spec-driven development workflows (Spec Kit / BMAD principles), copy-ready AI fix prompts inside reports, and automated `pytest` + `ruff` verification gates | `docs/`, `src/erboard/reporting/templates/`, `pyproject.toml` |
| **04. Shaping the Build** | Product decisions, driving the build loop, communicating across stakeholders, and high-agency ownership | Dual execution intents (Defect Review vs. Hiring Signals), 3 role-based stakeholder lenses, run-over-run delta diffing, and self-documenting `docs.json` `ⓘ` modals | `src/erboard/agents/hiring_signals/`, `src/erboard/reporting/templates/` |

---

## Pillar 01 · Building & Deploying AI Applications

### Core Philosophy: Reliable Systems from Unpredictable AI Components

LLMs are inherently stochastic: they can drift from JSON schemas, wrap answers in `<think>` reasoning traces, hallucinate file paths, or fail mid-run due to upstream rate limits (`HTTP 429`) and capacity spikes (`HTTP 503`). ERBoard wraps every probabilistic LLM call inside a **deterministic verification and recovery envelope**:

```mermaid
flowchart TD
    subgraph DeterministicIn["1. Deterministic Grounding"]
        Static["RepositoryAnalyzer<br/>(AST, Manifests, Git Blame)"]
        EvReg["Evidence Registry<br/>(Cryptographic ev-... IDs)"]
    end

    subgraph StochasticCore["2. Probabilistic LLM Execution"]
        LLM["LLMService<br/>(Gemini / Vertex / OpenRouter / Ollama)"]
    end

    subgraph DeterministicOut["3. Deterministic Guardrails & Recovery"]
        Sanitize["Strip &lt;think&gt; & Repair JSON<br/>(json_utils.py + format_retry.py)"]
        Coerce["Coerce Paths → ev-... IDs<br/>(evidence_coercion.py)"]
        Validate["Category & Provenance Guards<br/>(FindingValidator + SynthesisValidator)"]
        Matrix["Severity × Confidence → P0–P3<br/>(Deterministic Priority Matrix)"]
        Fallback["Deterministic Synthesis Fallback<br/>(Zero-Loss HTTP 503 Recovery)"]
    end

    Static --> EvReg --> LLM --> Sanitize --> Coerce --> Validate --> Matrix --> Fallback
```

---

### 1.1 LLM Foundations

<table>
<tr>
<td width="160" align="center">
  <img src="assets/icon-llm-foundations.svg" width="124" height="124" alt="LLM Foundations & Structured Schemas" /><br/>
  <sub><strong>Section 1.1</strong><br/>Model &amp; Schema Layer</sub>
</td>
<td>

**Industry Standard:** *Understand tokenization, context windows, sampling, reasoning effort, tool/schema calling, and choosing the right model mix or self-hosting.*

**ERBoard Implementation:**
* **Token Budgeting & Boundary-Aware Chunking:** Tracks exact prompt, completion, and total tokens per agent. For full-repository hiring assessments (`context.md`), ERBoard estimates tokens and partitions dumps along `FILE:` boundaries into `<= 175,000`-token chunks so files stay intact (splitting into bounded sub-parts only when a single file itself exceeds the chunk budget).

* **Provider-Agnostic Model Mix (`src/erboard/llm/`):** Unified `LLMService` abstraction across **Google Gemini AI Studio**, **Google Cloud Vertex AI** (both IAM/ADC and Express API key modes), **OpenRouter**, and **Local/Cloud Ollama**.

* **Reasoning Model Awareness:** Explicitly handles reasoning-heavy models by stripping `<think>...</think>` blocks prior to JSON parsing (`json_utils.py`), adjusting timeouts (`ERB_LLM_TIMEOUT_SECONDS`), and guiding users toward fast structured-output models that do not exhaust completion budgets on reasoning traces.

* **Native Schema Enforcement:** Uses structured output parsing (`beta.chat.completions.parse()` and Pydantic v2 JSON schemas) backed by self-healing retry loops (`format_retry.py`).

* **Self-Hosted vs. Cloud Privacy:** Supports 100% offline local inference via Ollama alongside cloud APIs, surfacing explicit data-retention notices per provider—including per-request **Zero Data Retention (`--zdr`)** enforcement on OpenRouter.

</td>
</tr>
</table>

---

### 1.2 Grounding Models with Data

<table>
<tr>
<td width="160" align="center">
  <img src="assets/icon-data-grounding.svg" width="124" height="124" alt="Deterministic Evidence Grounding" /><br/>
  <sub><strong>Section 1.2</strong><br/>Evidence &amp; Context</sub>
</td>
<td>

**Industry Standard:** *Decide what goes in the prompt vs. retrieved on demand, choose the right data representation, parse code/documents cleanly, and keep context free of noise.*

**ERBoard Implementation:**

* **Intent-Driven Context Strategy (Two Distinct Pipelines):**
  * **Intent 1 — Engineering Defect Review (`EvidenceSelector`):** Instead of naive vector RAG that misses structural relationships, ERBoard statically indexes files by architectural role (`SERVICE`, `API`, `DATA`, `CONFIG`, `TEST`, `INFRA`) and slices targeted sets of **12–24 files** per specialist according to declarative `EvidencePolicy` rules (`max_files`, `source_roles`, line budgets).

  * **Intent 2 — Hiring & Craft Signals (`context_dump.py`):** Dumps 100% of the repository into a structured `context.md` artifact partitioned into `<= 175k`-token chunks, evaluating all **18 hiring dimensions** in a single unified pass per chunk (`1x` token cost instead of `18x`).

* **Verifiable Evidence Provenance (`ev-...`):** Every code slice is registered with a deterministic evidence ID (`ev-...`) mapped to exact `file_path:line_start-line_end` coordinates. Findings lacking valid registered evidence IDs are rejected or coerced (`evidence_coercion.py`).

* **Data Hygiene & Secret Redaction:** Automatically excludes binary artifacts, summarizes bloated lockfiles (`uv.lock`, `package-lock.json`) to a 30-line structural header, respects `.gitignore`/`.erboardignore` exclusions, preserves safe templates (`.env.example`), strips sensitive credential files (`.env`, `id_rsa`, `cert.pem`, `credentials*.json`, `keys*.json`, `secrets.*`, `.aws/`, `.ssh/`, `.gnupg/`), and deterministically redacts inline secret literals locally (`<REDACTED_SECRET:...>`) before any prompt leaves the machine or hits `context.md`.

</td>
</tr>
</table>

---

### 1.3 Building Agentic Systems

<table>
<tr>
<td width="160" align="center">
  <img src="assets/icon-agentic-dag.svg" width="124" height="124" alt="Topological Multi-Agent DAG" /><br/>
  <sub><strong>Section 1.3</strong><br/>DAG &amp; Guardrails</sub>
</td>
<td>

**Industry Standard:** *Choose between predefined workflows and autonomous loops, design multi-agent orchestration, manage memory/long sessions, and enforce guardrails and governance.*

**ERBoard Implementation:**

* **Zero-Framework Topological DAG (`AgentDependencyResolver`):** Engineered from scratch in Python without heavy third-party agent frameworks (no LangChain/LangGraph). Compiles a Directed Acyclic Graph ensuring `repository-analyst` runs first to establish shared architectural context before 23 domain specialists (`SecurityAgent`, `ArchitectureAgent`, `ReliabilityAgent`, etc.) execute.

* **Multi-Agent Synthesis & Consensus (`ReviewSynthesisAgent`):** Consolidates overlapping specialist observations, deduplicates redundant alerts, preserves multi-agent consensus provenance (`finding_ids`), and extracts cross-cutting architectural themes.

* **Fault-Tolerant State & Checkpointing (`ReviewState` & `ReviewCheckpoint`):** Persists incremental review state to `~/.erboard/reports/<project>/checkpoint.json` after every agent completes. Interrupted or rate-limited runs resume seamlessly from the last completed agent (or pass `--fresh` to start over), while `HiringSignalAgent` forwards compact signal summaries across sequential `context.md` chunks to prevent duplicate findings.

* **Runtime Guardrails & CI/CD Governance:**
  * `FindingValidator` blocks specialists from emitting findings outside their declared domain category contract.
  * `SynthesisValidator` prevents the synthesis pass from inventing ungrounded evidence IDs or inflating severity.
  * `ReviewPolicyEvaluator` enforces deterministic CI/CD quality gates (`--fail-on critical|high|medium|low`) with predictable exit codes (`0` pass, `1` policy violation, `2` config error).

</td>
</tr>
</table>

---

### 1.4 & 1.5 Evaluation-Driven Development & Operating in Production

<table>
<tr>
<td width="160" align="center">
  <img src="assets/icon-eval-prod.svg" width="124" height="124" alt="Production Telemetry & Quality Gates" /><br/>
  <sub><strong>Sections 1.4 &amp; 1.5</strong><br/>Evals &amp; Telemetry</sub>
</td>
<td>

**Industry Standard:** *Iteratively evaluate system behavior, manage rate limits/latency/cost in production, and build observability around AI components.*

**ERBoard Implementation:**
* **Planted-Issue Evaluations & Regression Suite:** Validates defect recall, false-claim guards, and schema compliance via `tests/evals/test_score.py`, `tests/e2e/test_live_eval.py`, and the scheduled `live-llm` GitHub Actions job (`.github/workflows/tests.yml`), backed by deterministic unit, integration, and browser E2E `pytest` suites.

* **Adaptive Rate Pacing (`AdaptiveRatePacer`):** Zero-config sliding-window pacer that runs at `0s` delay on paid API tiers and automatically throttles requests on free/constrained tiers by inspecting quota headers and `HTTP 429` reset windows—differentiating rate limits (`429`) from transient capacity overload (`503`).

* **Interactive Telemetry & Offline Dashboards:** Every run emits granular per-agent latency, token consumption, deduplication ratio (`Noise Filtered %`), and run-over-run delta metrics into self-contained, offline HTML5/JS dashboards (`report.html` and `hiring-signals-report.html`) with WYSIWYG PDF export.

</td>
</tr>
</table>

---

## Pillar 02 · Software Engineering Fundamentals

AI engineering succeeds only when anchored in disciplined software engineering. ERBoard demonstrates Pillar 02 across its architecture and developer experience:

* **Modular, Strictly Typed Python `>= 3.13` Architecture:** Clean separation of domain contracts (`src/erboard/core/`), static intelligence (`src/erboard/repository/`), evidence slicing (`src/erboard/evidence/`), LLM providers (`src/erboard/llm/`), orchestration (`src/erboard/review/`), synthesis (`src/erboard/synthesis/`), policy gates (`src/erboard/policy/`), and local reporting (`src/erboard/reporting/`).

* **Layered Configuration Precedence:** Deterministic resolution order (`CLI Flags` $\rightarrow$ `Repository .env` $\rightarrow$ `Global ~/.erboard/.env` $\rightarrow$ `agent_config.json` $\rightarrow$ `Built-in Defaults`), guarded against read-only filesystems in CI runners.

* **Git-Aware Attribution & Fingerprinting:** Uses `git blame -w` (`GitContributorResolver`) to attribute findings accurately while ignoring whitespace-only commits, and computes deterministic finding fingerprints (`category::normalized_title::primary_path`) for historical delta comparison.

* **Interactive Triage Persistence (`POST /api/triage`):** Synchronizes developer triage decisions (`Open`, `In Progress`, `Acknowledged`, `False Positive`) across browser `localStorage`, `<project>_report_<timestamp>.json` files on disk, and cross-run `triage_state.json`.

* **Zero-Latency Shell Autocomplete (`erboard completion`):** Caches provider model catalogs locally in `~/.erboard/completions/` for instantaneous `<Tab>` completion in `bash`, `zsh`, and `fish`.

---

## Pillar 03 · Using Coding Agents

ERBoard is both a tool *for* engineers using coding agents and a codebase *built* using modern coding-agent workflows:

* **AI-Ready Fix Prompts Built Into Reports:** Every finding card in `report.html` includes a one-click **Copy AI Fix Prompt** action that packages the verified file path, line range, code excerpt, root-cause summary, and remediation guidance into a structured prompt ready for modern AI coding assistants.

* **Structured Agentic Development Workflows:** Features and documentation updates follow **Spec Kit** and **BMAD**-inspired spec-driven workflows, enforcing a codebase-grounded **Inspect $\rightarrow$ Propose $\rightarrow$ Approve $\rightarrow$ Apply $\rightarrow$ Verify** loop before any changes are applied.

* **Automated Verification Gates:** Every coding-agent iteration is validated against `uv run pytest` and `uv run ruff check .` before completion.

---

## Pillar 04 · Shaping the Build

High-agency AI engineering requires making clear product and architectural tradeoffs rather than defaulting to "one-size-fits-all" prompts:

* **Intent Isolation (Breadth vs. Depth):** Recognizing that defect hunting and candidate craft evaluation require opposite context strategies, ERBoard cleanly separates `erboard review <repo>` (24 targeted specialists over narrow file slices) from `erboard review <repo> --hiring-signals` (18-dimension full-repository chunked analysis).

* **Stakeholder-Centric UX:** Translates raw static and LLM signals into three tailored perspectives—**Executive Hiring Brief**, **Recruiter & Hiring Manager Lens**, and **Senior Engineer & Architect Lens**—with one-click role presets that filter and sort signals for each audience.

* **Self-Documenting Interfaces (`docs.json` + `ⓘ` Modals):** Decouples detailed metric explanations, priority formulas, and workflow guides into a portable per-project `docs.json` file accessible via `ⓘ` info buttons on every dashboard section, while keeping exported PDFs clean and clutter-free.

---

## Deliberate Architectural Boundaries & Future Evolution

In alignment with core AI systems engineering principles—*knowing when to use deterministic code versus an autonomous LLM*—ERBoard makes two intentional architectural choices:

1. **Bounded Deterministic Slicing over Open-Ended Tool Loops:** Rather than granting agents unrestricted CLI/MCP shell loops that can spiral in token cost and latency, ERBoard pre-computes static repository intelligence and feeds bounded, verifiable evidence slices (`EvidenceSelector`) or deterministic `<= 175k`-token chunks (`context.md`).

2. **Cross-Model Evaluation Matrix Evolution:** ERBoard already validates planted-defect recall and schema stability via `tests/evals/test_score.py`, `tests/e2e/test_live_eval.py`, and the scheduled `live-llm` CI job in `.github/workflows/tests.yml`. Expanding those automated runs into a historical cross-model precision/recall matrix across provider releases (Gemini, Vertex AI, OpenRouter, and Ollama) is the next natural evolution of its evaluation pipeline.

---

<div align="center">

*Built with deterministic rigor and agentic intelligence — **ERBoard (Engineering Review Board)***

</div>