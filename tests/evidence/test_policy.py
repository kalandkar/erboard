from erboard.evidence.policy import EvidencePolicy
from erboard.evidence.source_roles import SourceRole


def test_default_policy_has_broad_repository_access() -> None:
    policy = EvidencePolicy()

    assert policy.include_dependencies is True
    assert policy.include_infrastructure is True
    assert policy.include_ci is True
    assert policy.include_documentation is True
    assert policy.include_tests is True
    assert policy.include_configuration is True
    assert policy.max_files == 40


def test_policy_can_limit_source_roles() -> None:
    policy = EvidencePolicy(
        source_roles=[
            SourceRole.API,
            SourceRole.SERVICE,
        ],
        include_tests=False,
        max_files=20,
    )

    assert policy.source_roles == [
        SourceRole.API,
        SourceRole.SERVICE,
    ]
    assert policy.include_tests is False
    assert policy.max_files == 20
