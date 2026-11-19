from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from erboard.review.agent_config import AgentConfig

if TYPE_CHECKING:
    from erboard.agents.registry import AgentRegistry
    from erboard.repository.intelligence import RepositoryIntelligence

AI_KEYWORDS: frozenset[str] = frozenset(
    {
        "google-genai",
        "google.genai",
        "google-generativeai",
        "openai",
        "anthropic",
        "langchain",
        "llama-index",
        "llamaindex",
        "transformers",
        "torch",
        "ollama",
        "vllm",
        "litellm",
        "chromadb",
        "pinecone",
        "qdrant",
        "weaviate",
        "mistralai",
        "groq",
    }
)

DB_FRAMEWORKS: frozenset[str] = frozenset(
    {
        "sqlalchemy",
        "prisma",
        "typeorm",
        "mongoose",
        "django",
        "alembic",
        "psycopg2",
        "asyncpg",
        "tortoise-orm",
        "peewee",
        "hibernate",
        "sequelize",
        "knex",
        "drizzle",
    }
)

DB_DIR_NAMES: frozenset[str] = frozenset(
    {
        "migrations",
        "migration",
        "alembic",
        "prisma",
        "db",
        "database",
        "models",
        "model",
        "entities",
        "entity",
        "dao",
        "schemas",
        "schema",
        "sql",
    }
)

EVENT_FRAMEWORKS: frozenset[str] = frozenset(
    {
        "kafkajs",
        "kafka",
        "socket.io",
        "rabbitmq",
        "pika",
        "celery",
        "bullmq",
        "pulsar",
        "nats",
        "sqs",
        "sns",
        "pubsub",
    }
)

EVENT_DIR_NAMES: frozenset[str] = frozenset(
    {
        "events",
        "event",
        "kafka",
        "rabbitmq",
        "pubsub",
        "queues",
        "queue",
        "consumers",
        "consumer",
        "subscribers",
        "subscriber",
        "listeners",
        "listener",
    }
)


def _check_manifest_contents(
    repository_path: str,
    manifests: list[str],
    target_keywords: frozenset[str],
) -> bool:
    base = Path(repository_path)
    for rel_path in manifests:
        manifest_file = base / rel_path
        try:
            if manifest_file.is_file():
                content = manifest_file.read_text(encoding="utf-8", errors="replace").lower()
                if any(kw in content for kw in target_keywords):
                    return True
        except OSError:
            continue
    return False


def _has_ci_or_infra(intelligence: RepositoryIntelligence) -> bool:
    return bool(
        intelligence.ci_files
        or intelligence.infrastructure_files
        or intelligence.characteristics.get("has_ci")
        or intelligence.characteristics.get("has_infrastructure")
    )


def _has_ai_llm(intelligence: RepositoryIntelligence) -> bool:
    # 1. Frameworks detected
    for fw in intelligence.frameworks:
        if fw.lower() in AI_KEYWORDS:
            return True

    # 2. File and directory naming conventions
    for f in intelligence.files:
        parts = {p.lower() for p in Path(f).parts[:-1]}
        if parts & {"llm", "prompts", "prompt", "agents", "ai", "embeddings", "rag"}:
            return True

    # 3. Manifest keywords
    return _check_manifest_contents(
        intelligence.repository_path,
        intelligence.dependency_manifests,
        AI_KEYWORDS,
    )


def _has_database_or_data_layer(intelligence: RepositoryIntelligence) -> bool:
    # 1. Frameworks detected
    for fw in intelligence.frameworks:
        if fw.lower() in DB_FRAMEWORKS:
            return True

    # 2. File extensions and directory naming conventions
    for f in intelligence.files:
        f_lower = f.lower()
        if f_lower.endswith((".sql", ".prisma", ".sqlite", ".sqlite3")):
            return True
        parts = {p.lower() for p in Path(f).parts[:-1]}
        if parts & DB_DIR_NAMES:
            return True

    # 3. Manifest keywords
    return _check_manifest_contents(
        intelligence.repository_path,
        intelligence.dependency_manifests,
        DB_FRAMEWORKS,
    )


def _has_event_messaging(intelligence: RepositoryIntelligence) -> bool:
    # 1. Frameworks detected
    for fw in intelligence.frameworks:
        if fw.lower() in EVENT_FRAMEWORKS:
            return True

    # 2. File and directory naming conventions
    for f in intelligence.files:
        parts = {p.lower() for p in Path(f).parts[:-1]}
        if parts & EVENT_DIR_NAMES:
            return True

    # 3. Manifest keywords
    return _check_manifest_contents(
        intelligence.repository_path,
        intelligence.dependency_manifests,
        EVENT_FRAMEWORKS,
    )


class ContextAgentSelector:
    """Selects suitable specialist agents based on static repository intelligence and config."""

    def __init__(self, config: AgentConfig | None = None) -> None:
        self.config = config or AgentConfig()

    def select(
        self,
        intelligence: RepositoryIntelligence,
        registry: AgentRegistry | None = None,
    ) -> list[str]:
        selected: list[str] = []

        def add_agent(name: str) -> None:
            if name not in selected:
                selected.append(name)

        # 1. Always include baseline agents
        for agent_name in self.config.always_include:
            add_agent(agent_name)

        # 2. Agents mapped to detected application context types
        detected_types = intelligence.application_context.types or ["unknown"]
        for ptype in detected_types:
            type_agents = self.config.project_types.get(ptype, [])
            for agent_name in type_agents:
                add_agent(agent_name)

        # 3. Conditional signals
        if _has_ci_or_infra(intelligence):
            for agent_name in self.config.conditional_signals.get("has_ci_or_infra", []):
                add_agent(agent_name)

        if _has_ai_llm(intelligence):
            for agent_name in self.config.conditional_signals.get("has_ai_llm", []):
                add_agent(agent_name)

        if _has_database_or_data_layer(intelligence):
            for agent_name in self.config.conditional_signals.get("has_database_or_data_layer", []):
                add_agent(agent_name)

        if _has_event_messaging(intelligence):
            for agent_name in self.config.conditional_signals.get("has_event_messaging", []):
                add_agent(agent_name)

        # 4. Filter excluded agents (unconditionally exclude hiring signals from defect reviews)
        exclude_set = set(self.config.exclude_agents) | {"hiring-signals", "portfolio-hiring"}
        result = [name for name in selected if name not in exclude_set]

        # 5. Filter to agents registered in registry if provided
        if registry is not None:
            valid_names = {a.name for a in registry.all()}
            result = [name for name in result if name in valid_names]

        return result
