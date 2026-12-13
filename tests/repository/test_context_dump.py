from __future__ import annotations

from pathlib import Path

from erboard.repository.context_dump import (
    FileContextBlock,
    estimate_tokens,
    generate_repo_context_dump,
    is_probably_text_file,
    split_context_into_chunks,
)


def test_estimate_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("a") == 1
    # 3.5 chars per token heuristic:
    # 3 chars -> ceil(3 / 3.5) = 1
    # 4 chars -> ceil(4 / 3.5) = 2
    # 7 chars -> ceil(7 / 3.5) = 2
    # 8 chars -> ceil(8 / 3.5) = 3
    # 11 chars -> ceil(11 / 3.5) = 4
    assert estimate_tokens("123") == 1
    assert estimate_tokens("1234") == 2
    assert estimate_tokens("1234567") == 2
    assert estimate_tokens("12345678") == 3
    assert estimate_tokens("12345678901") == 4


def test_is_probably_text_file(tmp_path: Path):
    text_file = tmp_path / "hello.py"
    text_file.write_text("print('hello')", encoding="utf-8")
    assert is_probably_text_file(text_file) is True

    binary_file = tmp_path / "data.bin"
    binary_file.write_bytes(b"\x00\x01\x02\x03\xff")
    assert is_probably_text_file(binary_file) is False


def test_generate_repo_context_dump_skips_noise_and_summarizes_lockfiles(tmp_path: Path):
    # Source file
    src_dir = tmp_path / "src" / "app"
    src_dir.mkdir(parents=True)
    (src_dir / "main.py").write_text("def run():\n    print('ok')\n", encoding="utf-8")

    # Documentation
    (tmp_path / "README.md").write_text("# Project\nOverview here.\n", encoding="utf-8")

    # Lockfile (should be summarized)
    lockfile_lines = [f"package-{i} = 'hash-{i}'\n" for i in range(100)]
    (tmp_path / "uv.lock").write_text("".join(lockfile_lines), encoding="utf-8")

    # Noise directories that must be skipped
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("gitconfig", encoding="utf-8")

    venv_dir = tmp_path / ".venv" / "bin"
    venv_dir.mkdir(parents=True)
    (venv_dir / "activate").write_text("export PATH", encoding="utf-8")

    pycache_dir = tmp_path / "__pycache__"
    pycache_dir.mkdir()
    (pycache_dir / "test.cpython-313.pyc").write_text("cache", encoding="utf-8")

    pytest_cache = tmp_path / ".pytest_cache"
    pytest_cache.mkdir()
    (pytest_cache / "README.md").write_text("cache", encoding="utf-8")

    ruff_cache = tmp_path / ".ruff_cache"
    ruff_cache.mkdir()
    (ruff_cache / "index").write_text("ruff", encoding="utf-8")

    egg_info = tmp_path / "foo.egg-info"
    egg_info.mkdir()
    (egg_info / "PKG-INFO").write_text("metadata", encoding="utf-8")

    evals_results = tmp_path / "evals" / "results"
    evals_results.mkdir(parents=True)
    (evals_results / "run.json").write_text("{}", encoding="utf-8")

    # Noise file names
    (tmp_path / "review-gemini.txt").write_text("log", encoding="utf-8")
    (tmp_path / "run-debug.log").write_text("debug", encoding="utf-8")

    # Run generator
    dump = generate_repo_context_dump(tmp_path, output_filename="context.md")

    # context.md was written
    assert dump.output_path is not None
    assert dump.output_path.is_file()
    content = dump.output_path.read_text(encoding="utf-8")

    # Verified source & docs are present
    assert "FILE: src/app/main.py" in content
    assert "FILE: README.md" in content

    # Lockfile header and summary present
    assert "FILE: uv.lock" in content
    assert "Lockfile present in repository" in content
    assert "Full lockfile hash body omitted from context dump." in content

    # Noise directories and files omitted
    assert ".git" not in content
    assert ".venv" not in content
    assert "__pycache__" not in content
    assert ".pytest_cache" not in content
    assert ".ruff_cache" not in content
    assert "foo.egg-info" not in content
    assert "evals/results" not in content
    assert "review-gemini.txt" not in content
    assert "run-debug.log" not in content

    # Evidence catalog registered
    assert len(dump.evidence_items) == 3  # main.py, README.md, uv.lock
    for item in dump.evidence_items:
        assert item.evidence_id.startswith("ev-")
        assert len(item.evidence_id) == 19
        assert item.path in ("src/app/main.py", "README.md", "uv.lock")

    # Evidence map includes relative paths
    assert "src/app/main.py" in dump.evidence_map
    assert "README.md" in dump.evidence_map
    assert "uv.lock" in dump.evidence_map


def test_split_context_into_chunks_bounded_size():
    blocks: list[FileContextBlock] = []
    # Create 10 blocks, each ~500 tokens (2000 chars)
    for i in range(10):
        body = f"def function_{i}():\n    # " + ("x" * 1900) + "\n"
        tokens = estimate_tokens(body)
        blocks.append(
            FileContextBlock(
                relative_path=f"module_{i}.py",
                content=body,
                line_count=2,
                byte_count=len(body),
                evidence_id=f"ev-000000000000000{i}",
                estimated_tokens=tokens,
            )
        )

    # With max 1200 tokens per chunk, 10 blocks * ~500 tokens = ~5000 tokens => ~5 chunks
    chunks = split_context_into_chunks(blocks, max_tokens_per_chunk=1200)

    assert len(chunks) >= 4
    for c in chunks:
        assert c.estimated_tokens <= 1250
        assert len(c.file_paths) >= 1
        assert len(c.evidence_ids) >= 1
        assert "FILE: module_" in c.formatted_text


def test_split_context_large_single_file_subparts():
    # Single massive file ~4000 tokens (16000 chars)
    big_body = "\n".join([f"line_{i} = 'some data'" for i in range(500)])
    big_block = FileContextBlock(
        relative_path="huge_file.py",
        content=big_body,
        line_count=500,
        byte_count=len(big_body),
        evidence_id="ev-1111222233334444",
        estimated_tokens=estimate_tokens(big_body),
    )

    chunks = split_context_into_chunks([big_block], max_tokens_per_chunk=500)
    assert len(chunks) > 1
    for c in chunks:
        assert c.estimated_tokens <= 650
        assert "huge_file.py" in c.file_paths
        assert "FILE: huge_file.py (Part " in c.formatted_text


def test_generate_repo_context_dump_skips_bloat_dirs_and_large_files(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.py").write_text("print('app')", encoding="utf-8")

    # Bloat directories
    for d in ("uploads", "data", "artifacts", "logs", ".playwright-mcp", ".clinerules"):
        bd = tmp_path / d
        bd.mkdir()
        (bd / "item.txt").write_text("bloat", encoding="utf-8")

    # Bloat file extensions
    (src / "dump.sqlite3").write_text("sqlite data", encoding="utf-8")
    (src / "data.csv").write_text("col1,col2\n1,2", encoding="utf-8")
    (src / "app.min.js").write_text("var a=1;", encoding="utf-8")
    (src / "debug.log").write_text("log line", encoding="utf-8")

    # Large HTML file (>50KB)
    (src / "huge.html").write_text("<div>" + ("x" * 60_000) + "</div>", encoding="utf-8")

    # Large non-lockfile (>200KB)
    (src / "huge_data.txt").write_text("x" * 210_000, encoding="utf-8")

    # Lockfile (>200KB) should NOT be skipped, but summarized!
    (tmp_path / "uv.lock").write_text("lockfile\n" * 30_000, encoding="utf-8")

    dump = generate_repo_context_dump(tmp_path)
    file_paths = [b.relative_path for b in dump.file_blocks]

    assert "src/app.py" in file_paths
    assert "uv.lock" in file_paths
    assert "src/dump.sqlite3" not in file_paths
    assert "src/data.csv" not in file_paths
    assert "src/app.min.js" not in file_paths
    assert "src/debug.log" not in file_paths
    assert "src/huge.html" not in file_paths
    assert "src/huge_data.txt" not in file_paths
    for d in ("uploads", "data", "artifacts", "logs", ".playwright-mcp", ".clinerules"):
        assert not any(f.startswith(d) for f in file_paths)


def test_generate_repo_context_dump_excludes_secrets_and_preserves_templates(tmp_path: Path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.py").write_text("print('safe')", encoding="utf-8")
    (tmp_path / ".env.example").write_text("KEY=template", encoding="utf-8")

    # Sensitive files that must be excluded
    (tmp_path / ".env").write_text("SECRET=real", encoding="utf-8")
    (tmp_path / ".env.production").write_text("SECRET=prod", encoding="utf-8")
    (tmp_path / "private.key").write_text("PRIVATE_KEY", encoding="utf-8")
    (tmp_path / "cert.pem").write_text("CERTIFICATE", encoding="utf-8")
    (tmp_path / "id_rsa").write_text("RSA_KEY", encoding="utf-8")
    (tmp_path / "credentials.json").write_text('{"token": "secret"}', encoding="utf-8")

    # Sensitive directories
    aws_dir = tmp_path / ".aws"
    aws_dir.mkdir()
    (aws_dir / "credentials").write_text("aws_key", encoding="utf-8")

    ssh_dir = tmp_path / ".ssh"
    ssh_dir.mkdir()
    (ssh_dir / "id_ed25519").write_text("key", encoding="utf-8")

    dump = generate_repo_context_dump(tmp_path)
    file_paths = [b.relative_path for b in dump.file_blocks]

    assert "src/app.py" in file_paths
    assert ".env.example" in file_paths

    assert ".env" not in file_paths
    assert ".env.production" not in file_paths
    assert "private.key" not in file_paths
    assert "cert.pem" not in file_paths
    assert "id_rsa" not in file_paths
    assert "credentials.json" not in file_paths
    assert not any(f.startswith(".aws/") for f in file_paths)
    assert not any(f.startswith(".ssh/") for f in file_paths)


def test_generate_repo_context_dump_excludes_expanded_secrets_and_redacts_tracked_config(
    tmp_path: Path,
) -> None:
    (tmp_path / ".gitignore").write_text("ignored_config.json\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        'API_KEY = "AIzaSyD-9xYzAbCdEfGhIjKlMnOpQrStUvWxYz12345"\n',
        encoding="utf-8",
    )
    fake_vertex_key = "AQ." + "FakeVertexTestToken0123456789abcdef"
    (tmp_path / "config.json").write_text(
        f'{{"ERB_GEMINI_API_KEY": "{fake_vertex_key}"}}\n',
        encoding="utf-8",
    )
    (tmp_path / "ignored_config.json").write_text(
        '{"secret": "SHOULD_NOT_BE_READ"}\n',
        encoding="utf-8",
    )
    (tmp_path / "keys.json").write_text('{"k": "secret"}\n', encoding="utf-8")
    (tmp_path / "keys (Copy).json").write_text('{"k": "secret"}\n', encoding="utf-8")
    (tmp_path / "secrets.yml").write_text("token: secret\n", encoding="utf-8")
    (tmp_path / "service-account-prod.json").write_text('{"k": "secret"}\n', encoding="utf-8")
    (tmp_path / ".env.example").write_text("ERB_GEMINI_API_KEY=\n", encoding="utf-8")

    dump = generate_repo_context_dump(tmp_path, output_filename="context.md")
    file_paths = [b.relative_path for b in dump.file_blocks]

    assert "src/app.py" in file_paths
    assert "config.json" in file_paths
    assert ".env.example" in file_paths

    assert "ignored_config.json" not in file_paths
    assert "keys.json" not in file_paths
    assert "keys (Copy).json" not in file_paths
    assert "secrets.yml" not in file_paths
    assert "service-account-prod.json" not in file_paths

    assert dump.redacted_files_count == 2
    assert dump.total_redactions == 2
    assert "AIzaSyD" not in dump.full_text
    assert fake_vertex_key not in dump.full_text
    assert "SHOULD_NOT_BE_READ" not in dump.full_text
    assert "<REDACTED_SECRET:google_api_key>" in dump.full_text
    assert "<REDACTED_SECRET:google_vertex_key>" in dump.full_text
