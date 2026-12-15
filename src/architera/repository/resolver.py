"""Resolve local paths and remote Git repositories."""

import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import ParseResult, urlparse


class RepositoryURLError(ValueError):
    """Invalid or potentially sensitive repository URL."""


def validate_source(source: str) -> ParseResult:
    try:
        parsed = urlparse(source)
        if ("://" in source or parsed.scheme in {"https", "ssh"}) and (
            parsed.scheme not in {"https", "ssh"}
            or not parsed.hostname
            or any(character in source for character in "\r\n\t")
            or (parsed.username is not None and parsed.scheme != "ssh")
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError
        return parsed
    except ValueError:
        raise RepositoryURLError(
            "Use a plain HTTPS or SSH repository URL without credentials, query or fragment. "
            "Use a Git credential helper or SSH key."
        ) from None


def is_remote_repository(source: str) -> bool:
    """Determine whether a repository source is a supported Git URL."""
    try:
        parsed = validate_source(source)
    except RepositoryURLError:
        return False

    return parsed.scheme in {"https", "ssh"} and bool(parsed.hostname)


def resolve_repository_name(source: str) -> str:
    """Extract a repository name from a remote URL."""
    parsed = validate_source(source)
    name = Path(parsed.path.rstrip("/")).name
    name = name.removesuffix(".git")

    if not name or name in {".", ".."}:
        raise RepositoryURLError("Invalid repository name in URL.")

    return name


def clone_repository(
    source: str,
    destination: Path,
) -> None:
    """Clone a remote repository without downloading its full history."""
    validate_source(source)
    subprocess.run(
        [
            "git",
            "clone",
            "--depth",
            "1",
            "--",
            source,
            str(destination),
        ],
        check=True,
        capture_output=True,
        timeout=300,
    )


@contextmanager
def resolve_repository(source: str, *, revision: str | None = None) -> Iterator[Path]:
    """Resolve a repository source into a temporary or existing local path.

    Remote repositories are cloned into a temporary directory.
    Local repositories are used directly without modification.
    """
    parsed = validate_source(source)
    if parsed.scheme not in {"https", "ssh"}:
        root = Path(source).expanduser().resolve()

        if not root.is_dir():
            raise NotADirectoryError(root)

        yield root
        return

    repository_name = resolve_repository_name(source)

    with TemporaryDirectory(prefix="architera-") as temp_dir:
        root = Path(temp_dir) / repository_name

        if revision is None:
            clone_repository(source, root)
        else:
            restore_revision(source, root, revision)

        yield root


def restore_revision(source: str, root: Path, revision: str) -> None:
    """Fetch only the requested commit into a fresh temporary checkout."""
    if not is_remote_repository(source) or not re.fullmatch(
        r"[a-f0-9]{40}(?:[a-f0-9]{24})?", revision
    ):
        raise RepositoryURLError("Remote recovery requires the original Git revision.")
    root.mkdir()

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=root, check=True, capture_output=True, text=True, timeout=300
        ).stdout.strip()

    try:
        git("init", "--quiet")
        git("fetch", "--depth=1", "--no-tags", "--", source, revision)
        git("checkout", "--detach", "--quiet", revision)
        if git("rev-parse", "HEAD") != revision:
            raise RepositoryURLError("Restored Git revision does not match.")
    except (OSError, subprocess.SubprocessError) as error:
        raise RepositoryURLError("Cannot retrieve the original Git revision.") from error
