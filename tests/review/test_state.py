from erboard.core.agent import AgentResult
from erboard.repository.analyzer import RepositoryAnalyzer
from erboard.review.state import ReviewState


def test_review_state_stores_agent_results(
    tmp_path,
) -> None:
    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    state = ReviewState(
        repository=intelligence,
    )

    result = AgentResult(
        agent_name="repository-analyst",
        summary="Repository analyzed.",
    )

    state.add_result(result)

    assert state.has_result(
        "repository-analyst",
    )

    assert (
        state.get_result(
            "repository-analyst",
        )
        == result
    )


def test_review_state_returns_none_for_unknown_agent(
    tmp_path,
) -> None:
    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    state = ReviewState(
        repository=intelligence,
    )

    assert (
        state.get_result(
            "architecture-review",
        )
        is None
    )


def test_review_state_replaces_existing_result(
    tmp_path,
) -> None:
    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    state = ReviewState(
        repository=intelligence,
    )

    first = AgentResult(
        agent_name="repository-analyst",
        summary="First result.",
    )

    second = AgentResult(
        agent_name="repository-analyst",
        summary="Second result.",
    )

    state.add_result(first)
    state.add_result(second)

    assert (
        state.get_result(
            "repository-analyst",
        )
        == second
    )

    assert len(state.agent_results) == 1


def test_review_state_lists_completed_agents(
    tmp_path,
) -> None:
    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()

    state = ReviewState(
        repository=intelligence,
    )

    state.add_result(
        AgentResult(
            agent_name="security-review",
            summary="Security reviewed.",
        )
    )

    state.add_result(
        AgentResult(
            agent_name="architecture-review",
            summary="Architecture reviewed.",
        )
    )

    assert state.completed_agents() == [
        "architecture-review",
        "security-review",
    ]


def test_tracks_skipped_agents(
    tmp_path,
) -> None:
    intelligence = RepositoryAnalyzer(
        tmp_path,
    ).analyze()
    state = ReviewState(
        repository=intelligence,
    )

    assert state.was_skipped("architecture") is False

    state.mark_skipped("architecture")

    assert state.was_skipped("architecture") is True


def test_review_state_tracks_agent_evidence(tmp_path) -> None:
    state = ReviewState(
        repository=RepositoryAnalyzer(tmp_path).analyze(),
    )

    state.register_evidence(
        "architecture",
        {
            "ev-7c9d2f4a8b31e612",
            "ev-91a8c2d4e5f60718",
        },
    )

    assert state.evidence_ids_for("architecture") == {
        "ev-7c9d2f4a8b31e612",
        "ev-91a8c2d4e5f60718",
    }


def test_unknown_agent_has_no_evidence(tmp_path) -> None:
    state = ReviewState(
        repository=RepositoryAnalyzer(tmp_path).analyze(),
    )

    assert state.evidence_ids_for("security") == set()
