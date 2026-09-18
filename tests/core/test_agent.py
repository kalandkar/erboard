from erb.core.agent import AgentResult


def test_agent_result_supports_agent_specific_data() -> None:
    result = AgentResult(
        agent_name="example-agent",
        summary="Example analysis.",
        data={
            "custom_metric": 42,
            "architecture": "modular",
        },
    )

    assert result.score is None
    assert result.data["custom_metric"] == 42
    assert result.data["architecture"] == "modular"
