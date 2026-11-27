from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RedactionResult:
    """Result of deterministic content-level secret redaction."""

    text: str
    redaction_count: int
    categories: tuple[str, ...]


_SOURCE_CODE_EXTENSIONS = frozenset(
    {
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".java",
        ".go",
        ".rs",
        ".rb",
        ".php",
        ".cs",
        ".cpp",
        ".c",
        ".h",
        ".swift",
        ".kt",
    }
)

_PRIVATE_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"
    r"[\s\S]*?"
    r"-----END (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"
)

_TIER_A_PREFIX_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("google_api_key", re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35,}(?![A-Za-z0-9_-])")),
    ("google_vertex_key", re.compile(r"(?<![A-Za-z0-9_-])AQ\.[0-9A-Za-z_-]{20,}(?![A-Za-z0-9_-])")),
    ("openrouter_api_key", re.compile(r"\bsk-or-v1-[0-9a-fA-F]{32,}\b")),
    (
        "anthropic_api_key",
        re.compile(r"(?<![A-Za-z0-9_-])sk-ant-[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])"),
    ),
    (
        "openai_api_key",
        re.compile(
            r"(?<![A-Za-z0-9_-])sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])"
        ),
    ),
    ("aws_access_key", re.compile(r"\b(?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b")),
    ("github_token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("gitlab_token", re.compile(r"(?<![A-Za-z0-9_-])glpat-[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])")),
    ("slack_token", re.compile(r"(?<![A-Za-z0-9_-])xox[baprs]-[A-Za-z0-9-]{10,}(?![A-Za-z0-9_-])")),
    (
        "slack_webhook",
        re.compile(r"https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]+"),
    ),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_live_[0-9a-zA-Z]{24,}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{20,}\b")),
    (
        "jwt_token",
        re.compile(
            r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}(?![A-Za-z0-9_-])"
        ),
    ),
)

_URI_PASSWORD_RE = re.compile(
    r"((?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|amqps|https?|ftp)"
    r"://[^/\s:@\"'`]*:)([^/\s\"'`]{4,})(@[^/\s:@\"'`,;)}\]]+)"
)

_BEARER_TOKEN_RE = re.compile(r"(?i)\b(Bearer[ \t]+)([A-Za-z0-9._~+/=-]{20,})")

_QUOTED_ASSIGNMENT_RE = re.compile(
    r"(?P<prefix>(?:^|(?<=[\s{,(]))(?:export[ \t]+)?(?:[\"']?)"
    r"(?P<key>[A-Za-z_][A-Za-z0-9_.-]*)(?:[\"']?)"
    r"(?:[ \t]*:[ \t]*[A-Za-z0-9_.\[\] |?,<>]+[ \t]*=[ \t]*|[ \t]*[:=][ \t]*))"
    r"(?:\"(?P<dq>(?:\\.|[^\"\\\r\n])+)\"|'(?P<sq>(?:\\.|[^'\\\r\n])+)'"
    r"|`(?P<bq>(?:\\.|[^`\\\r\n])+)`)"
)

_BARE_ENV_INI_RE = re.compile(
    r"^[ \t]*(?:export[ \t]+)?(?P<key>[A-Za-z_][A-Za-z0-9_.-]*)[ \t]*=[ \t]*"
    r"(?P<value>[^\s\"'`#(\[{][^\r\n#]*?)[ \t]*(?P<comment>#.*)?$",
    re.MULTILINE,
)

_BARE_YAML_RE = re.compile(
    r"^[ \t]*(?:-[ \t]+)?(?P<key>[A-Za-z_][A-Za-z0-9_.-]*):[ \t]+"
    r"(?P<value>[^\s\"'`#\[{][^\r\n#]*?)[ \t]*(?P<comment>#.*)?$",
    re.MULTILINE,
)

_EXCLUDED_IDENTIFIERS = frozenset(
    {
        "dict_key",
        "cache_key",
        "primary_key",
        "foreign_key",
        "sort_key",
        "chunk_key",
        "key_name",
        "hotkey",
        "public_key",
        "idempotency_key",
        "partition_key",
        "routing_key",
        "api_key_env",
        "api_key_header",
        "api_key_name",
    }
)

_NON_SECRET_SUFFIXES = (
    "_key_env",
    "_key_header",
    "_key_name",
    "_key_var",
    "_env",
    "_header",
    "_name",
    "_var",
    "_field",
    "_label",
    "_hint",
    "_placeholder",
    "_prompt",
    "_message",
    "_error",
    "_regex",
    "_pattern",
    "_policy",
    "_rule",
    "_rules",
    "_format",
    "_length",
    "_min_length",
    "_max_length",
    "_url",
    "_path",
    "_file",
    "_dir",
    "_help",
    "_description",
    "_prefix",
    "_suffix",
    "_type",
    "_mode",
    "_count",
    "_schema",
    "_class",
    "_cls",
    "_hash",
    "_algo",
    "_algorithm",
)

_PASSWORD_TERMS = ("password", "passwd", "db_pass")

_SENSITIVE_TERMS = (
    "api_key",
    "apikey",
    "access_key",
    "secret_key",
    "private_key",
    "signing_key",
    "encryption_key",
    "master_key",
    "client_secret",
    "webhook_secret",
    "app_secret",
    "jwt_secret",
    "session_secret",
    "auth_token",
    "access_token",
    "refresh_token",
    "bearer_token",
    "api_token",
    "bot_token",
    "password",
    "passwd",
    "db_pass",
    "aws_secret_access_key",
)

_PLACEHOLDER_SUBSTRINGS = (
    "replace_with",
    "replace-with",
    "your_",
    "your-",
    "dummy",
    "fake",
    "placeholder",
    "changeme",
    "change_me",
    "change-me",
    "example",
    "sample",
    "test_key",
    "test-key",
    "mock_",
    "mock-",
    "todo",
    "xxxx",
    "****",
    "...",
    "redacted",
    "<your",
    "[your",
)

_URI_PLACEHOLDER_EXACT = frozenset(
    {
        "pass",
        "password",
        "secret",
        "changeme",
        "change_me",
        "change-me",
        "placeholder",
        "dummy",
        "example",
        "sample",
        "user",
        "pwd",
    }
)

_ENV_VAR_NAME_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
_SHELL_VAR_RE = re.compile(r"^\$[A-Za-z_][A-Za-z0-9_]*$")
_PERCENT_FMT_RE = re.compile(r"^%\([A-Za-z_][A-Za-z0-9_]*\)[sdfr]$")
_DOTTED_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+$")
_ALPHA_IDENT_RE = re.compile(r"^[A-Za-z_]+$")
_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])")
_OPENAI_LOWER_KEBAB_RE = re.compile(r"^[a-z-]+$")


def _shannon_entropy(value: str) -> float:
    """Compute Shannon entropy in bits per character."""
    if not value:
        return 0.0
    length = len(value)
    counts: dict[str, int] = {}
    for ch in value:
        counts[ch] = counts.get(ch, 0) + 1
    entropy = 0.0
    for count in counts.values():
        p = count / length
        entropy -= p * math.log2(p)
    return entropy


def _to_snake_case(identifier: str) -> str:
    leaf = identifier.rsplit(".", 1)[-1]
    snake = _CAMEL_BOUNDARY_RE.sub(r"\1_\2", leaf)
    return snake.replace("-", "_").lower()


def _classify_sensitive_identifier(raw_key: str) -> tuple[bool, bool]:
    """Return (is_sensitive, is_password) for an identifier or config key."""
    snake = _to_snake_case(raw_key)
    if snake in _EXCLUDED_IDENTIFIERS or snake.endswith(_NON_SECRET_SUFFIXES):
        return False, False

    if any(term in snake for term in _SENSITIVE_TERMS):
        is_password = any(term in snake for term in _PASSWORD_TERMS)
        return True, is_password

    return False, False


def _is_likely_placeholder(value: str, *, is_password: bool = False) -> bool:
    """Return True if value looks like a placeholder, template, or non-secret literal."""
    stripped = value.strip()
    if not stripped or len(stripped) < 8:
        return True

    if "<REDACTED_SECRET:" in stripped:
        return True

    lower = stripped.lower()
    if lower in {"true", "false", "null", "none", "undefined", "nan"}:
        return True

    if (
        (stripped.startswith("${") and stripped.endswith("}"))
        or (stripped.startswith("{{") and stripped.endswith("}}"))
        or (stripped.startswith("<") and stripped.endswith(">"))
        or (stripped.startswith("%") and stripped.endswith("%"))
        or _SHELL_VAR_RE.match(stripped)
        or _PERCENT_FMT_RE.match(stripped)
    ):
        return True

    if _ENV_VAR_NAME_RE.match(stripped):
        return True

    if any(token in lower for token in _PLACEHOLDER_SUBSTRINGS):
        return True

    if len(set(lower)) <= 2:
        return True

    if not is_password:
        if len(stripped) < 12:
            return True
        has_alpha = any(ch.isalpha() for ch in stripped)
        has_digit_or_sym = any(ch.isdigit() or not ch.isalnum() for ch in stripped)
        mixed_classes = has_alpha and has_digit_or_sym
        if not mixed_classes and _shannon_entropy(stripped) < 3.0:
            return True

    return False


def _is_uri_password_placeholder(password: str) -> bool:
    stripped = password.strip()
    if not stripped or "<REDACTED_SECRET:" in stripped:
        return True
    lower = stripped.lower()
    if lower in _URI_PLACEHOLDER_EXACT:
        return True
    if (
        (stripped.startswith("${") and stripped.endswith("}"))
        or (stripped.startswith("{{") and stripped.endswith("}}"))
        or (stripped.startswith("<") and stripped.endswith(">"))
        or _SHELL_VAR_RE.match(stripped)
    ):
        return True
    if any(token in lower for token in _PLACEHOLDER_SUBSTRINGS):
        return True
    return len(set(lower)) <= 1


def _should_skip_bare_value(value: str, *, is_password: bool) -> bool:
    if any(ch in value for ch in ("(", ")", "[", "]", "{", "}", ";", ",", " ", "\t")):
        return True
    if _DOTTED_IDENT_RE.match(value) or _ALPHA_IDENT_RE.match(value):
        return True
    return _is_likely_placeholder(value, is_password=is_password)


def _should_skip_tier_a_match(category: str, matched_text: str) -> bool:
    if category != "openai_api_key":
        return False
    body = matched_text[3:]
    if _OPENAI_LOWER_KEBAB_RE.match(body):
        return True
    lower = matched_text.lower()
    return any(token in lower for token in _PLACEHOLDER_SUBSTRINGS)


def _is_source_code_path(file_path: str | Path | None) -> bool:
    if file_path is None:
        return False
    return Path(file_path).suffix.lower() in _SOURCE_CODE_EXTENSIONS


def redact_secrets(text: str, *, file_path: str | Path | None = None) -> RedactionResult:
    """Redact inline secrets deterministically while preserving 1-to-1 line count."""
    if not text:
        return RedactionResult(text=text, redaction_count=0, categories=())

    redaction_count = 0
    categories_seen: list[str] = []

    def record(category: str) -> None:
        nonlocal redaction_count
        redaction_count += 1
        if category not in categories_seen:
            categories_seen.append(category)

    # Tier A.1: Multiline private key blocks (preserve exact newline/line count)
    def _replace_pem_block(match: re.Match[str]) -> str:
        record("private_key_block")
        newline_count = match.group(0).count("\n")
        return "\n".join(["<REDACTED_SECRET:private_key_block>"] * (newline_count + 1))

    result = _PRIVATE_KEY_BLOCK_RE.sub(_replace_pem_block, text)

    # Tier A.2: High-confidence provider/token prefixes
    for category, pattern in _TIER_A_PREFIX_RULES:

        def _replace_prefix(match: re.Match[str], cat: str = category) -> str:
            if _should_skip_tier_a_match(cat, match.group(0)):
                return match.group(0)
            record(cat)
            return f"<REDACTED_SECRET:{cat}>"

        result = pattern.sub(_replace_prefix, result)

    # Tier A.3: URI / DSN embedded passwords
    def _replace_uri_password(match: re.Match[str]) -> str:
        prefix, password, suffix = match.group(1), match.group(2), match.group(3)
        if _is_uri_password_placeholder(password):
            return match.group(0)
        record("uri_password")
        return f"{prefix}<REDACTED_SECRET:uri_password>{suffix}"

    result = _URI_PASSWORD_RE.sub(_replace_uri_password, result)

    # Tier A.4: Authorization Bearer literals
    def _replace_bearer(match: re.Match[str]) -> str:
        prefix, token = match.group(1), match.group(2)
        if _is_likely_placeholder(token, is_password=False):
            return match.group(0)
        record("bearer_token")
        return f"{prefix}<REDACTED_SECRET:bearer_token>"

    result = _BEARER_TOKEN_RE.sub(_replace_bearer, result)

    # Tier B.1: Quoted string literal assignments and key-value pairs
    def _replace_quoted_assignment(match: re.Match[str]) -> str:
        raw_key = match.group("key")
        is_sensitive, is_password = _classify_sensitive_identifier(raw_key)
        if not is_sensitive:
            return match.group(0)

        if match.group("dq") is not None:
            quote = '"'
            value = match.group("dq")
        elif match.group("sq") is not None:
            quote = "'"
            value = match.group("sq")
        else:
            quote = "`"
            value = match.group("bq")

        if _is_likely_placeholder(value, is_password=is_password):
            return match.group(0)

        category = "password" if is_password else "generic_secret"
        record(category)
        return f"{match.group('prefix')}{quote}<REDACTED_SECRET:{category}>{quote}"

    result = _QUOTED_ASSIGNMENT_RE.sub(_replace_quoted_assignment, result)

    # Tier B.2: Unquoted .env / INI / YAML bare literal assignments (skipped on source code)
    if not _is_source_code_path(file_path):

        def _replace_bare_assignment(match: re.Match[str]) -> str:
            raw_key = match.group("key")
            is_sensitive, is_password = _classify_sensitive_identifier(raw_key)
            if not is_sensitive:
                return match.group(0)

            value = match.group("value").strip()
            if _should_skip_bare_value(value, is_password=is_password):
                return match.group(0)

            category = "password" if is_password else "generic_secret"
            record(category)
            full = match.group(0)
            val_start = match.start("value") - match.start(0)
            val_end = match.end("value") - match.start(0)
            return f"{full[:val_start]}<REDACTED_SECRET:{category}>{full[val_end:]}"

        result = _BARE_ENV_INI_RE.sub(_replace_bare_assignment, result)
        result = _BARE_YAML_RE.sub(_replace_bare_assignment, result)

    return RedactionResult(
        text=result,
        redaction_count=redaction_count,
        categories=tuple(categories_seen),
    )
