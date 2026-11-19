from pathlib import Path

TEST_DIRECTORY_NAMES = {
    "test",
    "tests",
    "__tests__",
    "spec",
}


def detect_test_files(files: list[str]) -> list[str]:
    test_files: list[str] = []

    for filename in files:
        path = Path(filename)

        if any(part in TEST_DIRECTORY_NAMES for part in path.parts):
            test_files.append(filename)
            continue

        if (
            path.name.startswith("test_")
            or path.name.endswith("_test.py")
            or path.name.endswith(".test.ts")
            or path.name.endswith(".test.tsx")
            or path.name.endswith(".test.js")
            or path.name.endswith(".spec.ts")
            or path.name.endswith(".spec.tsx")
            or path.name.endswith(".spec.js")
        ):
            test_files.append(filename)

    return sorted(test_files)
