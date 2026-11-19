from erboard.evidence.provenance import build_evidence_id


def test_same_evidence_produces_same_id() -> None:
    first = build_evidence_id(
        source="src/service.py",
        line_start=10,
        line_end=20,
        content="class Service:\n    pass",
    )
    second = build_evidence_id(
        source="src/service.py",
        line_start=10,
        line_end=20,
        content="class Service:\n    pass",
    )

    assert first == second
    assert first.startswith("ev-")
    assert len(first) == 19


def test_different_content_produces_different_id() -> None:
    first = build_evidence_id(
        source="src/service.py",
        line_start=10,
        line_end=20,
        content="class Service:\n    pass",
    )
    second = build_evidence_id(
        source="src/service.py",
        line_start=10,
        line_end=20,
        content="class Repository:\n    pass",
    )

    assert first != second


def test_different_location_produces_different_id() -> None:
    first = build_evidence_id(
        source="src/service.py",
        line_start=10,
        line_end=20,
        content="class Service:\n    pass",
    )
    second = build_evidence_id(
        source="src/service.py",
        line_start=11,
        line_end=21,
        content="class Service:\n    pass",
    )

    assert first != second
