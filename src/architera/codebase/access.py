"""Restricted read-only access to repository source files."""

import os
import stat
from pathlib import Path, PurePosixPath

from architera.codebase.policy import (
    AccessPolicy,
    CodebaseAccessError,
)
from architera.models.snapshot import RepositorySnapshot


class RepositoryAccess:
    """Expose only permitted files from a repository snapshot."""

    def __init__(
        self,
        root: Path,
        snapshot: RepositorySnapshot,
        policy: AccessPolicy | None = None,
    ) -> None:
        self.root = root.resolve(strict=True)

        if not self.root.is_dir():
            raise ValueError("Repository root must be a directory.")

        self.policy = policy if policy is not None else AccessPolicy()

        self._allowed_paths = frozenset(
            file.path for file in snapshot.files if self.policy.permits_path(file.path)
        )

    @property
    def allowed_paths(self) -> tuple[str, ...]:
        """Return the deterministic file allowlist."""
        return tuple(sorted(self._allowed_paths))

    def require_source_access(self) -> None:
        """Require explicit permission to access source text."""
        if not self.policy.allow_source_access:
            raise CodebaseAccessError("Source code access is disabled.")

    def read_text(self, path: str) -> str:
        """Read a permitted regular UTF-8 file within byte limits."""
        self.require_source_access()

        if path not in self._allowed_paths or not self.policy.permits_path(path):
            raise CodebaseAccessError("File is not permitted for investigation.")

        return read_local_text(self.root, path, self.policy)


def read_local_text(root: Path, path: str, policy: AccessPolicy) -> str:
    """Read inventory text for local scanning. Investigation also requires its allowlist."""
    if not policy.permits_path(path):
        raise CodebaseAccessError("File is outside the permitted paths.")
    try:
        content = _read_bytes(root, path, policy.max_file_bytes)
    except OSError as error:
        raise CodebaseAccessError("Unable to safely read repository file.") from error
    if b"\x00" in content:
        raise CodebaseAccessError("Binary files are not supported.")
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CodebaseAccessError("File is not valid UTF-8 text.") from error


def _read_bytes(root: Path, path: str, max_file_bytes: int) -> bytes:
    """Open each path component without following symlinks."""
    if (
        not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
        or os.open not in os.supports_dir_fd
    ):
        raise CodebaseAccessError("Secure source access is unsupported on this platform.")

    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

    parts = PurePosixPath(path).parts

    directory_fd = os.open(
        root,
        directory_flags,
    )

    try:
        for part in parts[:-1]:
            next_fd = os.open(
                part,
                directory_flags,
                dir_fd=directory_fd,
            )

            os.close(directory_fd)
            directory_fd = next_fd

        file_fd = os.open(
            parts[-1],
            file_flags,
            dir_fd=directory_fd,
        )

        try:
            metadata = os.fstat(file_fd)

            if not stat.S_ISREG(metadata.st_mode):
                raise CodebaseAccessError("Only regular files are supported.")

            if metadata.st_nlink != 1:
                raise CodebaseAccessError("Hard-linked files are not supported.")

            if metadata.st_size > max_file_bytes:
                raise CodebaseAccessError("File exceeds the configured byte limit.")

            with os.fdopen(file_fd, "rb", closefd=False) as stream:
                content = stream.read(max_file_bytes + 1)

            if len(content) > max_file_bytes:
                raise CodebaseAccessError("File exceeds the configured byte limit.")

            return content

        finally:
            os.close(file_fd)

    finally:
        os.close(directory_fd)
