"""Resolve local paths and remote Git repositories."""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse


def is_remote_repository(source: str) -> bool:
    """Determine whether a repository source is a supported Git URL."""
    parsed = urlparse(source)

    return parsed.scheme in {"https", "ssh"} and bool(parsed.hostname)


def resolve_repository_name(source: str) -> str:
    """Extract a repository name from a remote URL."""
    parsed = urlparse(source)
    name = Path(parsed.path.rstrip("/")).name
    name = name.removesuffix(".git")

    if not name or name in {".", ".."}:
        raise ValueError(f"Invalid repository URL: {source}")

    return name


def clone_repository(
    source: str,
    destination: Path,
) -> None:
    """Clone a remote repository without downloading its full history."""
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
        timeout=300,
    )


@contextmanager
def resolve_repository(source: str) -> Iterator[Path]:
    """Resolve a repository source into a temporary or existing local path.

    Remote repositories are cloned into a temporary directory.
    Local repositories are used directly without modification.
    """
    if not is_remote_repository(source):
        root = Path(source).expanduser().resolve()

        if not root.is_dir():
            raise NotADirectoryError(root)

        yield root
        return

    repository_name = resolve_repository_name(source)

    with TemporaryDirectory(prefix="architera-") as temp_dir:
        root = Path(temp_dir) / repository_name

        clone_repository(source, root)

        yield root
