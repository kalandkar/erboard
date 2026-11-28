# ERBoard Architecture & Engineering Internals

> [!NOTE]
> Looking for end-user guides? See the **[ERBoard Documentation](https://erboard.pages.dev/docs/)**.

This directory contains **internal architecture diagrams, specifications, and engineering design documents** of ERBoard.

## Architecture & Diagrams

- [Architecture Overview](diagrams/architecture-overview.md): High-level component map from static repository intelligence and multi-agent orchestration through synthesis and CI/CD quality gates.
- [System Flow](diagrams/system-flow.md): Comprehensive end-to-end execution flow diagram covering static analysis, agent scheduling, checkpointing, synthesis, and quality gates.
- [Review Execution Sequence](diagrams/review-sequence.md): Chronological sequence diagram illustrating component interactions between CLI, runner, LLM providers, and reporting.

## Internal Specifications & Engineering Design

- [Custom Multi-Agent Orchestration & Agentic Design](agentic-architecture.md): Deep dive into ERBoard's zero-framework multi-agent DAG, scoped evidence policies, synthesis engine, checkpointing, and reliability layer.
- [Application Context](application-context.md): Deterministic repository application-type detection and classification principles.
- [AI Engineering Skills Alignment](ai-engineering-skills-alignment.md): Maps ERBoard's architecture, context grounding, multi-agent DAG, and reliability guardrails against the AI Engineering Skills Map.
