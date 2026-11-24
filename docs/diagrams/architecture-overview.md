# Architecture Overview

**ERBoard (Engineering Review Board)** is an automated engineering review framework. Rather than acting as a simple code wrapper or generic prompt assistant, ERBoard uses specialized review agents—each focused on a specific engineering discipline—operating on static repository intelligence and structured code evidence.

Specialist findings are consolidated and synthesized by a dedicated synthesis agent to eliminate duplicates, identify cross-cutting architectural themes, and derive actionable priorities. The resulting findings can then be evaluated against deterministic quality gates (`--fail-on`) to enforce engineering standards in local development and continuous integration.

## High-Level System Architecture

```mermaid
flowchart TD
    subgraph Input["Repository & Input"]
        Repo["Target Repository"]
        Config["Configuration & Signals<br/>(~/.erboard, .env, agent_config.json)"]
    end

    subgraph StaticAnalysis["Static Repository Intelligence"]
        Analyzer["RepositoryAnalyzer<br/>(Languages, Frameworks, Context)"]
        Selector["EvidenceSelector<br/>(Targeted File & Manifest Slices)"]
    end

    subgraph Orchestration["Review Orchestration Engine"]
        Profile["Profile Resolver<br/>(auto, full, quality, domain)"]
        Scheduler["Dependency Resolver<br/>(Topological Agent Ordering)"]
        Runner["AgentRunner & Checkpoint Manager"]
    end

    subgraph Agents["Specialist Review Agents"]
        Foundation["repository-analyst<br/>(Foundation Context)"]
        DefectAgents["23 Defect Specialist Agents<br/>(Architecture, Security, Reliability, etc.)"]
        LLM["LLM Provider Abstraction<br/>(Gemini, Vertex AI, OpenRouter, Ollama)"]
    end

    subgraph SynthesisLayer["Consolidation & Quality Gate"]
        Synthesizer["ReviewSynthesisAgent<br/>(Deduplication & Cross-Cutting Themes)"]
        Priority["Priority Derivation<br/>(P0 - P3 Urgency)"]
        Policy["ReviewPolicyEvaluator<br/>(--fail-on Quality Gate)"]
    end

    subgraph Outputs["Reporting & Dashboards"]
        TerminalUI["Rich Terminal Display"]
        JsonReport["Machine-Readable JSON"]
        Dashboard["Interactive HTML Dashboard<br/>(Offline, Delta Diff, Triage, PDF)"]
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

## Layer Responsibilities

1. **Repository & Input (`src/erboard/cli.py`, `src/erboard/review/agent_config.json`):** Resolves layered `.env` credentials, CLI flags, and `agent_config.json` rules for the target repository.
2. **Static Repository Intelligence (`src/erboard/repository/`, `src/erboard/evidence/`):** Deterministically detects languages, frameworks, lockfiles, and application archetypes (`cli`, `service`, `worker`, `frontend`, `library`, `tooling`) and registers cryptographic `ev-...` evidence slices before any LLM call runs.
3. **Review Orchestration Engine (`src/erboard/review/`):** Resolves review profiles (`auto`, `full`, `quality`, or domain-specific profiles), orders agents topologically so `repository-analyst` runs first, and persists incremental checkpoints to `~/.erboard/reports/<project>/checkpoint.json`.
4. **Specialist Review Agents (`src/erboard/agents/`, `src/erboard/llm/`):** Executes the foundation `repository-analyst` followed by up to 23 discipline specialists through a provider-agnostic LLM layer (Google Gemini, Vertex AI, OpenRouter, and Ollama) with schema validation and self-healing format retries. *(For full-repository candidate craft evaluation via `--hiring-signals`, see [System Flow Diagram](system-flow.md).)*
5. **Consolidation & Quality Gate (`src/erboard/synthesis/`, `src/erboard/policy/`):** `ReviewSynthesisAgent` deduplicates overlapping findings, groups systemic themes, derives deterministic `P0–P3` priorities from `Severity × Confidence`, and evaluates `--fail-on` exit codes (`0`, `1`, `2`, `130`).
6. **Reporting & Dashboards (`src/erboard/report/`, `src/erboard/reporting/`):** Emits Rich terminal summaries, deterministic JSON (`--format json`), and self-contained offline HTML5 dashboards (`report.html`) with triage persistence and PDF export.

---

> For comprehensive execution flows and sequence diagrams, see the [Documentation Index](../README.md):
> - [Custom Multi-Agent Orchestration & Agentic Design](../agentic-architecture.md)
> - [System Flow Diagram](system-flow.md)
> - [Review Sequence Diagram](review-sequence.md)
> - [AI Engineering Skills Alignment](../ai-engineering-skills-alignment.md)