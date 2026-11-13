# Custom Multi-Agent Orchestration & Agentic Design

Engineering Review Board (ERB) does not rely on third-party agentic frameworks such as LangChain, LangGraph, CrewAI, or AutoGen. Instead, it implements a **custom, purpose-built multi-agent architecture from scratch in Python**, built directly on official LLM client SDKs (`google-genai`, `openai`, and Ollama REST) and **Pydantic v2**.

*(Note: References to `langchain` or `langgraph` in the repository exist strictly within the static repository scanner heuristics to detect whether a target codebase being reviewed uses those libraries.)*

---

## Architectural Pillars

```mermaid
flowchart LR
    subgraph Core["1. Agent Contract (src/erb/core/)"]
        BaseAgent["Agent Base Class"]
        EvPolicy["Scoped EvidencePolicy"]
        CatGuard["Category & Provenance Guards"]
    end

    subgraph DAG["2. Orchestration & State (src/erb/review/)"]
        Resolver["AgentDependencyResolver\n(Topological DAG)"]
        State["ReviewState & ReviewCheckpoint\n(Incremental Persistence)"]
    end

    subgraph LLM["3. Reliability & Schema Layer (src/erb/llm/)"]
        SDKs["Direct SDKs\n(google-genai / openai)"]
        FormatRetry["Self-Healing Schema Enforcement\n(Pydantic v2 + format_retry.py)"]
        Pacer["AdaptiveRatePacer & Backoff"]
    end

    subgraph Synth["4. Consensus & Triage (src/erb/synthesis/)"]
        Synthesizer["ReviewSynthesisAgent\n(Deduplication & Themes)"]
        Priority["Deterministic Priority\n(Severity × Confidence → P0–P3)"]
    end

    Core --> DAG --> LLM --> Synth
```


## 1. Direct LLM Client Layer

**Location:** `src/erb/llm/`

Rather than routing prompts through heavyweight abstraction middleware, ERB communicates directly with model providers through a lightweight, provider-agnostic `LLMService` interface.

- **`google-genai`:** Official Google GenAI SDK for direct interaction with Gemini AI Studio and Google Cloud Vertex AI, supporting both IAM/ADC and Express API key modes.
- **`openai`:** Universal OpenAI-compatible client interface used to interact with OpenRouter—including per-request Zero Data Retention (ZDR) enforcement—and local or cloud Ollama instances.

## 2. Agent Dependency Resolution — Topological DAG

**Location:** `src/erb/review/dependencies.py`

- `AgentDependencyResolver` constructs a directed acyclic graph (DAG) of all selected agents and computes a deterministic topological execution plan.
- Rejects circular dependencies and unknown agent references upfront.
- Ensures foundation intelligence agents, such as `repository-analyst`, execute first and propagate structured findings into the context of dependent discipline specialists.

## 3. Specialist Multi-Agent System

**Locations:** `src/erb/core/agent.py` and `src/erb/agents/`

All 25 registered agents—including `ArchitectureAgent`, `SecurityAgent`, `ReliabilityAgent`, `DevOpsAgent`, and `HiringSignalAgent`—inherit from a strict `Agent` base class. Each agent encapsulates:

- **Domain-specific prompts:** Tailored system and user instructions establish specialist boundaries and prevent agents from drifting into unrelated disciplines.
- **Scoped evidence access:** Declarative `EvidencePolicy` rules—such as `max_files`, allowed source roles, and excerpt limits—control which repository files `EvidenceSelector` provides to the agent.
- **Allowed finding categories:** `FindingValidator` enforces each agent’s declared category contract at runtime. Findings outside that contract are rejected before entering `ReviewState`.
- **Execution prerequisites:** Explicit dependency declarations are consumed by the topological scheduler.

## 4. Synthesis & Consensus Engine

**Location:** `src/erb/synthesis/`

- `ReviewSynthesisAgent` (`src/erb/synthesis/agent.py`) acts as the lead adjudicator after all specialist agents complete.
- Consolidates overlapping observations, deduplicates issues while preserving multi-agent provenance (`finding_ids`), and extracts cross-cutting architectural themes.
- `SynthesisValidator` enforces strict invariants: synthesis cannot invent ungrounded evidence IDs, silently drop findings, or inflate severity or confidence beyond what the source specialists established.
- Derived urgency tiers (`P0–P3`) are computed deterministically from calibrated severity × confidence matrices rather than arbitrary LLM guesswork.

## 5. Structured Output & Self-Healing Schema Enforcement

**Locations:** `src/erb/llm/format_retry.py` and `src/erb/llm/json_utils.py`

- Pydantic v2 powers structured outputs, JSON schema generation, and finding validation.
- **Self-healing format retry:** When a model returns malformed JSON or violates the Pydantic schema, ERB strips `<think>` blocks, repairs truncated brackets or trailing commas, and triggers an automatic retry loop without crashing the review.
- **Evidence ID coercion:** `evidence_coercion.py` resolves raw file paths returned by models back to their registered `ev-...` provenance IDs.

## 6. State Management & Fault-Tolerant Checkpointing

**Location:** `src/erb/review/`

- `ReviewState` (`src/erb/review/state.py`) tracks the review lifecycle, including registered evidence items, per-agent findings, skipped agents, and transitive dependency isolation.
- `ReviewCheckpoint` (`src/erb/review/checkpoint.py`) persists incremental state to disk after each agent finishes.
- If a run is interrupted with Ctrl+C or encounters a transient network failure, `--resume` hydrates the checkpoint and runs only the remaining or failed agents.

## 7. Custom Reliability & Rate-Pacing Layer

**Locations:** `src/erb/llm/rate_pacer.py` and `src/erb/llm/retry.py`

- **Adaptive rate pacing:** `AdaptiveRatePacer` is a zero-configuration sliding-window rate pacer. It runs with no delay on paid API tiers and dynamically throttles free-tier requests by inspecting quota and 429 metadata.
- **Smart backoff and recovery:** `retry.py` distinguishes HTTP 429 rate limits—which enforce quota-reset windows—from HTTP 503 model overload errors, which trigger capacity backoff. It also runs an automatic recovery pass for transient specialist failures before synthesis.
- **End-to-end telemetry:** Tracks prompt, completion, and total token usage alongside per-agent execution durations, without external observability middleware.
