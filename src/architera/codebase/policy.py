"""Access policies for read-only codebase investigation."""

from dataclasses import dataclass
from pathlib import PurePosixPath

SENSITIVE_NAMES = frozenset(
    {
        ".env",
        ".netrc",
        ".git-credentials",
        "credentials.json",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
        "local.properties",
        "keystore.properties",
        "google-services.json",
        "googleservice-info.plist",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
    }
)

SENSITIVE_SUFFIXES = frozenset(
    {
        ".pem",
        ".key",
        ".p12",
        ".pfx",
        ".jks",
        ".keystore",
        ".kdbx",
    }
)

EXCLUDED_DIRECTORIES = frozenset(
    {
        ".git",
        ".ssh",
        ".aws",
        ".gnupg",
        ".architera",
        ".venv",
        ".gradle",
        "node_modules",
        "__pycache__",
        "build",
        "dist",
    }
)


class CodebaseAccessError(ValueError):
    """Raised when codebase access is rejected."""


def is_safe_relative_path(path: str) -> bool:
    """Check that a path is canonical and repository-relative."""
    if not path or path != path.strip():
        return False

    if "\\" in path or ":" in path:
        return False

    if any(ord(character) < 32 for character in path):
        return False

    parsed = PurePosixPath(path)

    return (
        not parsed.is_absolute()
        and parsed.as_posix() == path
        and path != "."
        and ".." not in parsed.parts
    )


def is_sensitive_path(path: str) -> bool:
    """Detect sensitive paths using conservative filename rules."""
    parsed = PurePosixPath(path.casefold())
    name = parsed.name

    return (
        name in SENSITIVE_NAMES
        or name.startswith(".env.")
        or parsed.suffix in SENSITIVE_SUFFIXES
        or bool(set(parsed.parts) & EXCLUDED_DIRECTORIES)
    )


@dataclass(frozen=True)
class AccessPolicy:
    """Explicit limits for source-level investigation."""

    allow_source_access: bool = False
    max_file_bytes: int = 128 * 1024
    max_read_lines: int = 200
    max_line_chars: int = 1000
    max_search_results: int = 50
    max_search_files: int = 200
    max_list_results: int = 200
    allowed_components: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        """Validate configured access limits."""
        limits = (
            self.max_file_bytes,
            self.max_read_lines,
            self.max_line_chars,
            self.max_search_results,
            self.max_search_files,
            self.max_list_results,
        )

        if any(limit < 1 for limit in limits):
            raise ValueError("All access limits must be positive.")

        if self.allowed_components is not None:
            for component in self.allowed_components:
                if not is_safe_relative_path(component):
                    raise ValueError("Invalid allowed component path.")

    def permits_path(self, path: str) -> bool:
        """Check metadata-level permission for a path."""
        if not is_safe_relative_path(path):
            return False

        if is_sensitive_path(path):
            return False

        if self.allowed_components is None:
            return True

        parsed = PurePosixPath(path)

        return any(
            parsed == PurePosixPath(component) or PurePosixPath(component) in parsed.parents
            for component in self.allowed_components
        )
