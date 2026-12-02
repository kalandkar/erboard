from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from urllib.parse import urlparse, urlunparse

_MAX_MARKDOWN_CHARS = 25_000
_MAX_RETURNED_URLS = 5

_EXCLUDED_HOSTS: frozenset[str] = frozenset(
    {
        "github.com",
        "raw.githubusercontent.com",
        "gist.github.com",
        "gitlab.com",
        "bitbucket.org",
        "pypi.org",
        "test.pypi.org",
        "npmjs.com",
        "npmjs.org",
        "crates.io",
        "rubygems.org",
        "packagist.org",
        "shields.io",
        "img.shields.io",
        "badge.fury.io",
        "codecov.io",
        "coveralls.io",
        "localhost",
        "127.0.0.1",
        "example.com",
        "example.org",
    }
)

_DOC_URL_KEY_PRIORITY: tuple[str, ...] = (
    "documentation",
    "docs",
    "doc",
    "manual",
    "guide",
    "homepage",
)
_DOC_URL_KEYS: frozenset[str] = frozenset(_DOC_URL_KEY_PRIORITY)

_GENERIC_PROJECT_TOKENS: frozenset[str] = frozenset(
    {
        "app",
        "cli",
        "api",
        "web",
        "src",
        "lib",
        "tool",
        "docs",
        "doc",
        "repo",
        "project",
        "code",
        "server",
        "client",
        "service",
        "core",
        "pkg",
        "package",
        "module",
        "plugin",
        "sdk",
        "kit",
    }
)

_MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*$")
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_DOC_HEADING_RE = re.compile(r"\b(docs?|documentation)\b")
_DOC_HINT_RE = re.compile(r"\b(docs?|documentation|guides?|manuals?|reference|website|handbook)\b")
_DOCS_ROOT_SUFFIXES: tuple[str, ...] = ("/docs/", "/doc/", "/documentation/")


def _is_excluded_host(netloc: str) -> bool:
    host = netloc.lower().split(":", 1)[0].strip(".")
    if not host:
        return True
    return any(host == excluded or host.endswith(f".{excluded}") for excluded in _EXCLUDED_HOSTS)


def _normalize_doc_url(raw_url: str) -> str | None:
    cleaned = raw_url.strip().rstrip(".,;:)>\"'")
    if not cleaned:
        return None
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return None

    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if scheme not in {"http", "https"} or not netloc or not parsed.hostname:
        return None
    if _is_excluded_host(netloc):
        return None

    return urlunparse((scheme, netloc, parsed.path, parsed.params, parsed.query, ""))


def _extract_project_tokens(*names: str | None) -> set[str]:
    tokens: set[str] = set()
    for name in names:
        if not name or not isinstance(name, str):
            continue
        lowered = name.strip().lower()
        if not lowered:
            continue
        for part in re.split(r"[^a-z0-9]+", lowered):
            if len(part) >= 3 and part not in _GENERIC_PROJECT_TOKENS:
                tokens.add(part)
        collapsed = re.sub(r"[^a-z0-9]+", "", lowered)
        if len(collapsed) >= 3 and collapsed not in _GENERIC_PROJECT_TOKENS:
            tokens.add(collapsed)
    return tokens


def _extract_urls_from_mapping(mapping: object) -> list[str]:
    if not isinstance(mapping, dict):
        return []
    lowered_items = {str(k).strip().lower(): v for k, v in mapping.items() if isinstance(k, str)}
    urls: list[str] = []
    for key in _DOC_URL_KEY_PRIORITY:
        if key in _DOC_URL_KEYS:
            value = lowered_items.get(key)
            if isinstance(value, str):
                normalized = _normalize_doc_url(value)
                if normalized:
                    urls.append(normalized)
    return urls


def _extract_tier_a_manifests(
    repo_path: Path,
    file_set: set[str],
) -> tuple[list[str], list[str]]:
    tier_a_urls: list[str] = []
    project_names: list[str] = []

    if "pyproject.toml" in file_set:
        pyproject_path = repo_path / "pyproject.toml"
        if pyproject_path.is_file():
            try:
                data = tomllib.loads(pyproject_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, tomllib.TOMLDecodeError):
                data = {}
            if isinstance(data, dict):
                project_section = data.get("project")
                if isinstance(project_section, dict):
                    name = project_section.get("name")
                    if isinstance(name, str):
                        project_names.append(name)
                    tier_a_urls.extend(_extract_urls_from_mapping(project_section.get("urls")))

                tool_section = data.get("tool")
                if isinstance(tool_section, dict):
                    poetry = tool_section.get("poetry")
                    if isinstance(poetry, dict):
                        poetry_name = poetry.get("name")
                        if isinstance(poetry_name, str):
                            project_names.append(poetry_name)
                        tier_a_urls.extend(_extract_urls_from_mapping(poetry.get("urls")))
                        for key in ("documentation", "homepage"):
                            val = poetry.get(key)
                            if isinstance(val, str):
                                normalized = _normalize_doc_url(val)
                                if normalized:
                                    tier_a_urls.append(normalized)

    if "package.json" in file_set:
        pkg_path = repo_path / "package.json"
        if pkg_path.is_file():
            try:
                pkg_data = json.loads(pkg_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, json.JSONDecodeError, ValueError):
                pkg_data = {}
            if isinstance(pkg_data, dict):
                name = pkg_data.get("name")
                if isinstance(name, str):
                    project_names.append(name)
                homepage = pkg_data.get("homepage")
                if isinstance(homepage, str):
                    normalized = _normalize_doc_url(homepage)
                    if normalized:
                        tier_a_urls.append(normalized)

    if "Cargo.toml" in file_set:
        cargo_path = repo_path / "Cargo.toml"
        if cargo_path.is_file():
            try:
                cargo_data = tomllib.loads(cargo_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, tomllib.TOMLDecodeError):
                cargo_data = {}
            if isinstance(cargo_data, dict):
                package_section = cargo_data.get("package")
                if isinstance(package_section, dict):
                    name = package_section.get("name")
                    if isinstance(name, str):
                        project_names.append(name)
                    for key in ("documentation", "homepage"):
                        val = package_section.get(key)
                        if isinstance(val, str):
                            normalized = _normalize_doc_url(val)
                            if normalized:
                                tier_a_urls.append(normalized)

    return tier_a_urls, project_names


def _contains_project_token(text: str, project_tokens: set[str]) -> bool:
    if not project_tokens:
        return False
    lowered = text.lower()
    return any(token in lowered for token in project_tokens)


def _extract_tier_b_markdown(
    repo_path: Path,
    file_set: set[str],
    project_tokens: set[str],
) -> list[str]:
    tier_b_urls: list[str] = []

    for rel_path in ("README.md", "docs/README.md"):
        if rel_path not in file_set:
            continue
        md_path = repo_path / rel_path
        if not md_path.is_file():
            continue
        try:
            content = md_path.read_text(encoding="utf-8", errors="replace")[:_MAX_MARKDOWN_CHARS]
        except OSError:
            continue

        is_docs_readme = rel_path == "docs/README.md"
        in_docs_section = False

        for line in content.splitlines():
            heading_match = _MARKDOWN_HEADING_RE.match(line)
            if heading_match:
                heading_text = heading_match.group(1).strip().lower()
                in_docs_section = bool(_DOC_HEADING_RE.search(heading_text))
                continue

            line_lower = line.lower()
            for link_match in _MARKDOWN_LINK_RE.finditer(line):
                link_text = link_match.group(1).strip()
                raw_url = link_match.group(2).strip()
                normalized = _normalize_doc_url(raw_url)
                if normalized is None:
                    continue

                parsed = urlparse(normalized)
                host = (parsed.hostname or "").lower()
                path_lower = parsed.path.lower()
                link_lower = link_text.lower()

                rule_1 = is_docs_readme and bool(
                    _DOC_HINT_RE.search(line_lower) or _DOC_HINT_RE.search(link_lower)
                )
                rule_2 = in_docs_section and bool(_DOC_HINT_RE.search(link_lower))
                host_has_token = _contains_project_token(host, project_tokens)
                text_has_token_and_doc = _contains_project_token(
                    link_lower, project_tokens
                ) and bool(_DOC_HINT_RE.search(link_lower))
                rule_3 = (
                    host_has_token
                    or text_has_token_and_doc
                    or ("/docs" in path_lower and host_has_token)
                )

                if rule_1 or rule_2 or rule_3:
                    tier_b_urls.append(normalized)

    return tier_b_urls


def _canonical_norm_path(path: str) -> str:
    if path in ("", "/"):
        return "/"
    return path if path.endswith("/") else f"{path}/"


def _collapse_doc_urls(urls: list[str]) -> list[str]:
    if not urls:
        return []

    deduped: list[str] = []
    seen_exact: set[str] = set()
    for url in urls:
        if url not in seen_exact:
            seen_exact.add(url)
            deduped.append(url)

    parsed_entries = [(url, urlparse(url)) for url in deduped]

    # Deduplicate equivalent paths like /docs and /docs/ on the same host (prefer trailing '/')
    best_by_norm_key: dict[tuple[str, str, str], str] = {}
    ordered_norm_keys: list[tuple[str, str, str]] = []
    for url, parsed in parsed_entries:
        norm_key = (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            _canonical_norm_path(parsed.path),
        )
        if norm_key not in best_by_norm_key:
            best_by_norm_key[norm_key] = url
            ordered_norm_keys.append(norm_key)
        elif url.endswith("/") and not best_by_norm_key[norm_key].endswith("/"):
            best_by_norm_key[norm_key] = url

    unique_urls = [best_by_norm_key[key] for key in ordered_norm_keys]
    unique_parsed = [(url, urlparse(url)) for url in unique_urls]

    hosts_with_subpaths: set[tuple[str, str]] = set()
    docs_roots_by_host: dict[tuple[str, str], list[str]] = {}
    for _url, parsed in unique_parsed:
        host_key = (parsed.scheme.lower(), parsed.netloc.lower())
        norm_path = _canonical_norm_path(parsed.path)
        if norm_path != "/":
            hosts_with_subpaths.add(host_key)
            if any(norm_path.lower().endswith(suffix) for suffix in _DOCS_ROOT_SUFFIXES):
                docs_roots_by_host.setdefault(host_key, []).append(norm_path.lower())

    collapsed: list[str] = []
    for url, parsed in unique_parsed:
        host_key = (parsed.scheme.lower(), parsed.netloc.lower())
        norm_path = _canonical_norm_path(parsed.path)

        if norm_path == "/" and host_key in hosts_with_subpaths:
            continue

        norm_path_lower = norm_path.lower()
        root_prefixes = docs_roots_by_host.get(host_key, ())
        if any(
            norm_path_lower.startswith(prefix) and len(norm_path_lower) > len(prefix)
            for prefix in root_prefixes
        ):
            continue

        collapsed.append(url)
        if len(collapsed) >= _MAX_RETURNED_URLS:
            break

    return collapsed


def detect_external_docs(
    repo_path: Path,
    files: list[str],
    *,
    repository_name: str | None = None,
) -> list[str]:
    """Detect external documentation portal URLs deterministically and offline.

    Uses authoritative package manifests (Tier A) and project-scoped links in
    ``README.md`` / ``docs/README.md`` (Tier B), filtering out code hosting,
    package registries, badges, and unrelated third-party dependency docs.
    """
    file_set = {f.replace("\\", "/").lstrip("/") for f in files if f}
    tier_a_urls, manifest_names = _extract_tier_a_manifests(repo_path, file_set)
    project_tokens = _extract_project_tokens(repository_name, repo_path.name, *manifest_names)
    tier_b_urls = _extract_tier_b_markdown(repo_path, file_set, project_tokens)
    return _collapse_doc_urls([*tier_a_urls, *tier_b_urls])
