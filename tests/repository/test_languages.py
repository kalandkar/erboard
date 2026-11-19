from erboard.repository.languages import detect_languages


def test_detects_python() -> None:
    files = [
        "src/main.py",
        "src/service.py",
        "README.md",
    ]

    assert detect_languages(files) == ["Python"]


def test_detects_multiple_languages() -> None:
    files = [
        "backend/main.py",
        "frontend/App.tsx",
        "frontend/index.ts",
    ]

    assert detect_languages(files) == ["Python", "TypeScript"]
