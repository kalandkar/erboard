from collections import Counter
from pathlib import Path

from erboard.repository.intelligence import FileStatistics


def collect_file_statistics(
    repository_path: Path,
    files: list[str],
) -> FileStatistics:
    extensions = Counter()
    total_lines = 0

    for filename in files:
        path = repository_path / filename

        suffix = path.suffix.lower()

        if suffix:
            extensions[suffix] += 1

        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        total_lines += len(content.splitlines())

    return FileStatistics(
        total_files=len(files),
        total_lines=total_lines,
        files_by_extension=dict(sorted(extensions.items())),
    )
