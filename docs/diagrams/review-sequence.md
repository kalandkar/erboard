# ERBoard Review Execution Sequence

## Overview
This sequence diagram shows the step-by-step interaction between core ERBoard subsystems during an automated review session.

## Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    actor User as Developer / CI
    participant CLI as Typer CLI (erboard.cli)
    participant Config as ReviewConfig & Settings
    participant Analyzer as RepositoryAnalyzer
    participant Selector as EvidenceSelector
    participant Runner as ReviewRunner
    participant Registry as AgentRegistry
    participant Agents as Specialist Agents
    participant LLM as LLMService (Gemini/Vertex AI/OpenRouter/Ollama)
    participant Synthesizer as ReviewSynthesisAgent
    participant Policy as ReviewPolicyEvaluator
    participant Formatter as ReportFormatter & Server

    User->>CLI: erboard review . --profile quality --fail-on high
    CLI->>Config: resolve_review_config(repo, profile, fail_on)
    Config-->>CLI: ReviewConfig instance

    CLI->>Analyzer: analyze(repository)
    Analyzer-->>CLI: RepositoryIntelligence

    CLI->>Selector: select(intelligence)
    Selector-->>CLI: RepositoryContext (Evidence items)

    CLI->>Runner: run(config, context, intelligence)
    Runner->>Registry: resolve_agents(profiles)
    Registry-->>Runner: Topological execution list

    loop For each scheduled agent
        Runner->>Agents: execute(context, prior_results)
        Agents->>LLM: request_structured_completion(prompt, schema)
        LLM-->>Agents: Structured findings JSON
        Agents-->>Runner: AgentResult (validated findings)
        Runner->>Runner: save_checkpoint()
    end

    Runner->>Synthesizer: synthesize(all_agent_results)
    Synthesizer->>LLM: consolidate_and_deduplicate(findings)
    LLM-->>Synthesizer: Synthesized findings & themes
    Synthesizer-->>Runner: SynthesizedResults

    Runner->>Policy: evaluate(synthesized_findings, threshold)
    Policy-->>Runner: PolicyResult (passed / failed)

    Runner-->>CLI: FinalReviewReport
    CLI->>Formatter: format_report(terminal / json)
    Formatter-->>User: Rendered output / Exit code (0 or 1)
```

## Key Interactions
1. **Config Resolution**: Merges CLI overrides, trusted repository `.erboard/.env` or `.env` (with `--trust-repo-env`), and global `~/.erboard/.env`.
2. **Deterministic Context**: Repository evidence is indexed before agent execution, ensuring consistent evidence grounding.
3. **Sequential Execution & Isolation**: Each specialist agent runs with strict category constraints and persists intermediate checkpoints.
4. **Synthesis Validation**: Synthesizer ensures that consolidated findings retain valid provenance pointers back to source specialist IDs.
5. **Deterministic Exit Codes**: The CLI derives exit codes strictly from policy evaluation results (0 for pass, 1 for fail).

