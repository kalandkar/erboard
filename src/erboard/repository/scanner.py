import fnmatch
import re
from pathlib import Path

from erboard.repository.ignore import IgnoreMatcher

SECRET_DIRECTORIES = {
    ".aws",
    ".ssh",
    ".gnupg",
    "secrets",
}

DEFAULT_IGNORED_DIRECTORIES = {
    ".git",
    ".erboard",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    ".idea",
    ".vscode",
    ".aws",
    ".ssh",
    ".gnupg",
    "secrets",
}

DEFAULT_IGNORED_PATH_PATTERNS = {
    "evals/fixtures/**",
    "evals/results/**",
}

SAFE_ENV_TEMPLATES = {
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.dist",
}

_SAFE_TEMPLATE_SUFFIX_RE = re.compile(
    r"\.(?:example|sample|template)\.(?:json|ya?ml|toml|ini|env)$"
)

SECRET_EXTENSIONS = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".tfvars",
    ".tfvars.json",
    ".ppk",
    ".kdbx",
}

SECRET_FILE_PATTERNS = (
    ".env",
    ".env.*",
    "id_rsa",
    "id_rsa.*",
    "id_ed25519",
    "id_ed25519.*",
    "id_ecdsa",
    "id_ecdsa.*",
    "id_dsa",
    "id_dsa.*",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".pgpass",
    ".htpasswd",
    ".dockercfg",
    "auth.json",
    "credentials.json",
    "credentials.*.json",
    "*credentials*.json",
    "keys.json",
    "keys *.json",
    "keys_*.json",
    "keys-*.json",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "secrets.toml",
    "secrets.ini",
    "service-account*.json",
    "service_account*.json",
    "client_secret*.json",
    "firebase-adminsdk*.json",
)


def is_secret_or_credential_file(name: str) -> bool:
    """Determine whether a file is a sensitive secret, credential, or key file."""
    name_lower = name.lower()
    if name_lower in SAFE_ENV_TEMPLATES:
        return False
    if _SAFE_TEMPLATE_SUFFIX_RE.search(name_lower):
        return False
    if name_lower == ".env" or name_lower.startswith(".env."):
        return True
    for ext in SECRET_EXTENSIONS:
        if name_lower.endswith(ext):
            return True
    return any(fnmatch.fnmatch(name_lower, pat) for pat in SECRET_FILE_PATTERNS)


class RepositoryScanner:
    def __init__(
        self,
        repository_path: Path,
        ignored_directories: set[str] | None = None,
        ignored_path_patterns: set[str] | None = None,
        exclude_secrets: bool = True,
        respect_gitignore: bool = True,
    ) -> None:
        self.repository_path = repository_path.resolve()
        if ignored_directories is None:
            self.ignored_directories = DEFAULT_IGNORED_DIRECTORIES
        else:
            self.ignored_directories = ignored_directories

        if ignored_path_patterns is None:
            self.ignored_path_patterns = DEFAULT_IGNORED_PATH_PATTERNS
        else:
            self.ignored_path_patterns = ignored_path_patterns

        self.exclude_secrets = exclude_secrets
        self.respect_gitignore = respect_gitignore

    @staticmethod
    def _matches_path_pattern(path_posix: str, pattern: str) -> bool:
        normalized_pattern = pattern.replace("\\", "/").lstrip("/")
        if normalized_pattern.endswith("/**"):
            prefix = normalized_pattern[:-3].rstrip("/")
            return path_posix == prefix or path_posix.startswith(f"{prefix}/")
        return fnmatch.fnmatchcase(path_posix, normalized_pattern)

    def scan_files(self) -> list[Path]:
        if not self.repository_path.exists():
            raise FileNotFoundError(self.repository_path)

        if not self.repository_path.is_dir():
            raise NotADirectoryError(self.repository_path)

        candidates: list[tuple[Path, str]] = []

        for path in self.repository_path.rglob("*"):
            if not path.is_file():
                continue

            relative_path = path.relative_to(self.repository_path)

            if any(part in self.ignored_directories for part in relative_path.parts):
                continue

            relative_posix = relative_path.as_posix()
            if any(
                self._matches_path_pattern(relative_posix, pattern)
                for pattern in self.ignored_path_patterns
            ):
                continue

            if self.exclude_secrets and (
                is_secret_or_credential_file(path.name)
                or any(part.lower() in SECRET_DIRECTORIES for part in relative_path.parts[:-1])
            ):
                continue

            candidates.append((path, relative_posix))

        if not candidates:
            return []

        matcher = IgnoreMatcher(
            self.repository_path,
            respect_gitignore=self.respect_gitignore,
        )
        ignored_rel_paths = matcher.filter_ignored([rel for _, rel in candidates])

        files = [path for path, rel in candidates if rel not in ignored_rel_paths]
        return sorted(files)

    def relative_files(self) -> list[str]:
        return [path.relative_to(self.repository_path).as_posix() for path in self.scan_files()]
