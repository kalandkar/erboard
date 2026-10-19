# Repository Application Context

## Application context

Application context is derived from repository evidence and describes the types of software present in the repository.

A repository may have multiple application types.

The detector is deterministic and does not use an LLM.

### Supported Application Types

* `cli`: Command-line tools and utilities (e.g. entrypoints in `pyproject.toml` `[project.scripts]`, `package.json` `bin`, or CLI interfaces).
* `service`: Long-running HTTP/network services and APIs (e.g. FastAPI, Express, Spring Boot, HTTP routing and server listen handlers).
* `worker`: Background task runners and event/queue consumers (e.g. Celery, Kafka consumers, queue loops).
* `library`: Reusable packages intended for import without application startup (e.g. package manifests without application entrypoints).
* `frontend`: Browser and client applications (e.g. React, Vue, Svelte, UI components, frontend build scripts).
* `tooling`: Developer tooling, code generators, linters, analyzers, and evaluation harnesses.
* `unknown`: Insufficient positive evidence to determine application type.

> `unknown` means insufficient positive evidence, not an inferred application type.

### Classification Principles

1. **Evidence-Derived**: Classification requires concrete positive signals (entrypoints, startup calls, UI structures) rather than mere presence of an isolated dependency.
2. **Multi-Characteristic**: A repository is not forced into a single bucket. Full-stack applications can be `service` and `frontend`, while developer tools can be `cli` and `tooling`.
3. **Traceability**: Every positive type classification attaches the supporting file and manifest evidence signals.
