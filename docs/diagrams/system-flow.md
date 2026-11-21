# ERBoard System Flow

## Overview
This document illustrates the end-to-end execution flow of the **ERBoard (Engineering Review Board)**, from CLI invocation and repository intelligence extraction to multi-agent specialist execution, finding synthesis, quality gate evaluation, and multi-format reporting.

## Execution Flow Diagram

```mermaid
flowchart TD
    Start(["CLI Invocation: erboard review <repo>"]) --> ParseConfig["Resolve ReviewConfig & Layered Env<br/>(CLI flags → Target .env → ~/.erboard/.env)"]
    ParseConfig --> Decision{Review Mode?}

    %% Standard Review Path
    Decision -->|"Standard Defect Review"| AnalyzeRepo["RepositoryAnalyzer: Extract Languages, Frameworks, App Types"]
    AnalyzeRepo --> SelectEvidence["EvidenceSelector: Build Structured Code & Manifest Slices"]
    SelectEvidence --> ResolveProfile["ProfileResolver: Map Profiles to Agents (auto, full, domain)"]
    ResolveProfile --> TopologicalOrder["AgentDependencyResolver: Compute Topological Order"]
    TopologicalOrder --> CheckpointCheck{"Checkpoint Available<br/>and not --fresh?"}
    CheckpointCheck -->|Yes| LoadCheckpoint["Load Completed Agent States"]
    CheckpointCheck -->|No| InitRunner["Initialize Clean AgentRunner"]
    LoadCheckpoint --> ExecLoop
    InitRunner --> ExecLoop["Execute Specialist Agents Sequentially"]

    ExecLoop --> SpecialistLLM["LLM Service Call with Retry & Rate Pacing<br/>(Gemini / Vertex AI / OpenRouter / Ollama)"]
    SpecialistLLM --> ValidateFindings["Validate Finding Schemas & Category Contracts"]
    ValidateFindings --> SaveCheckpoint["Persist Checkpoint (~/.erboard/reports/<project>/checkpoint.json)"]
    SaveCheckpoint --> MoreAgents{"More Agents in Plan?"}
    MoreAgents -->|Yes| ExecLoop
    MoreAgents -->|No| Synthesis["ReviewSynthesisAgent: Deduplicate & Consolidate Themes"]

    Synthesis --> CalibratePriority["Derive Objective Priorities (P0–P3)<br/>Based on Severity & Confidence"]
    CalibratePriority --> EvaluatePolicy["ReviewPolicyEvaluator: Check --fail-on Threshold"]
    EvaluatePolicy --> GenerateReports["Emit Terminal Output, JSON Report, and HTML Dashboard"]
    GenerateReports --> ExitCode(["Exit Code: 0 (Passed) / 1 (Policy Failed) / 2 (Config Error) / 130 (SIGINT)"])

    %% Isolated Hiring Signals Path
    Decision -->|"--hiring-signals"| DumpContext["Step 1: Dump Full Repository Context (context.md)<br/>Summarize Lockfiles, Skip Noise"]
    DumpContext --> ChunkTokens["Step 2: Safe Token Chunker<br/>Partition along file boundaries (<= 175k tokens)"]
    ChunkTokens --> SequentialHiring["Step 3: Sequential HiringSignalAgent Execution<br/>AdaptiveRatePacer & Forward Prior Signals"]
    SequentialHiring --> GenerateHiringReports["Emit hiring-signals JSON & hiring-signals-report.html"]
    GenerateHiringReports --> ExitCode
```

## Phase Descriptions

### Phase 1: Repository Intelligence & Evidence Selection
- `RepositoryAnalyzer` scans file structures, manifest declarations (`pyproject.toml`, `package.json`, etc.), tests, and git metadata.
- `ApplicationContext` categorizes the software types (`cli`, `service`, `worker`, `frontend`, `library`, `tooling`).
- `EvidenceSelector` registers deterministic evidence IDs (`ev-...`) for targeted file slices to prevent hallucinations.

### Phase 2: Agent Resolution & Topological Scheduling
- `ProfileResolver` evaluates the requested profiles (`auto`, `quality`, `full`, etc.) against `agent_config.json`.
- `AgentDependencyResolver` establishes topological ordering, guaranteeing `repository-analyst` executes first to provide shared foundation context.

### Phase 3: Specialist Execution & Fault Tolerance
- Each specialist agent executes within its strict discipline boundary (rejecting disallowed finding categories).
- Checkpoints are persisted to disk to allow seamless automatic resumption on transient interruptions (or `--fresh` to start over).

### Phase 4: Synthesis & Objective Priority Derivation
- `ReviewSynthesisAgent` eliminates duplicate observations across specialists, establishes cross-cutting themes, and maintains source provenance (`finding_ids`).
- Priorities (`P0` through `P3`) are deterministically calculated using calibrated Severity and Confidence matrices.

### Phase 5: Quality Gate Enforcement & Reporting
- `ReviewPolicyEvaluator` assesses consolidated findings against the `--fail-on` threshold.
- Formatted reports are rendered to the terminal, exported to structured JSON, or served via the local HTML dashboard server (`erboard dashboard`).

