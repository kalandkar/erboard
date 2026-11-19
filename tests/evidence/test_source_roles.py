from erboard.evidence.source_roles import (
    SourceRole,
    classify_source_file,
)


def test_classifies_entrypoint() -> None:
    assert (
        classify_source_file(
            "src/server.ts",
        )
        == SourceRole.ENTRYPOINT
    )


def test_classifies_api_file() -> None:
    assert (
        classify_source_file(
            "src/routes/users.ts",
        )
        == SourceRole.API
    )


def test_classifies_service_file() -> None:
    assert (
        classify_source_file(
            "src/services/user_service.ts",
        )
        == SourceRole.SERVICE
    )


def test_classifies_data_file() -> None:
    assert (
        classify_source_file(
            "src/repositories/user_repository.ts",
        )
        == SourceRole.DATA
    )


def test_classifies_worker_file() -> None:
    assert (
        classify_source_file(
            "src/workers/email_worker.ts",
        )
        == SourceRole.WORKER
    )


def test_classifies_generic_source() -> None:
    assert (
        classify_source_file(
            "src/utils/parser.ts",
        )
        == SourceRole.GENERIC
    )
