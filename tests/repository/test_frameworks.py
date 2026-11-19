from pathlib import Path

from erboard.repository.frameworks import detect_frameworks


def test_detects_node_frameworks(
    tmp_path: Path,
) -> None:
    package_json = tmp_path / "package.json"

    package_json.write_text(
        """
        {
          "dependencies": {
            "express": "^5.0.0",
            "react": "^19.0.0",
            "socket.io": "^4.0.0"
          }
        }
        """,
        encoding="utf-8",
    )

    frameworks = detect_frameworks(
        tmp_path,
        ["package.json"],
    )

    assert "Express" in frameworks
    assert "React" in frameworks
    assert "Socket.IO" in frameworks
