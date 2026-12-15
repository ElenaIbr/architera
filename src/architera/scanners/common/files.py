"""File discovery and metadata collection for repository scanning."""

import hashlib
import os
import subprocess
from pathlib import Path

from architera.models.file import FileInventoryEntry
from architera.scanners.common.git import is_git_repository
from architera.scanners.common.languages import detect_language

IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".architera",
    ".gradle",
    "node_modules",
    "build",
    "dist",
    "DerivedData",
}

CHUNK_SIZE = 64 * 1024


def discover_git_files(root: Path) -> list[Path]:
    """Discover tracked and non-ignored untracked repository files."""
    result = subprocess.run(
        [
            "git",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "-z",
        ],
        cwd=root,
        capture_output=True,
        check=True,
        timeout=30,
    )

    return [root / os.fsdecode(file) for file in result.stdout.split(b"\0") if file]


def discover_filesystem_files(root: Path) -> list[Path]:
    """Discover files without relying on Git."""
    files: list[Path] = []

    for directory, subdirectories, filenames in os.walk(root):
        subdirectories[:] = [name for name in subdirectories if name not in IGNORED_DIRECTORIES]

        files.extend(Path(directory) / filename for filename in filenames)

    return files


def _is_sensitive(file: Path) -> bool:
    name = file.name.lower()
    return (
        name
        in {
            ".env",
            ".netrc",
            ".git-credentials",
            "local.properties",
            "keystore.properties",
            "id_rsa",
            "id_ed25519",
            "credentials.json",
        }
        or name.startswith(".env.")
        or name.endswith((".key", ".pem", ".p12", ".pfx", ".jks", ".keystore"))
    )


def discover_files(root: Path) -> list[Path]:
    """Discover repository files using Git or filesystem traversal."""
    root = root.resolve()

    if not root.is_dir():
        raise NotADirectoryError(root)

    if is_git_repository(root):
        candidates = discover_git_files(root)
    else:
        candidates = discover_filesystem_files(root)

    return sorted(
        {
            file
            for file in candidates
            if ".architera" not in file.relative_to(root).parts
            and not _is_sensitive(file)
            and file.is_file()
            and not file.is_symlink()
            and file.resolve() == file
        }
    )


def analyze_file(file: Path, root: Path) -> FileInventoryEntry:
    """Collect file metadata and calculate a SHA-256 content hash."""
    hasher = hashlib.sha256()
    language = detect_language(file)

    size_bytes = 0
    newline_count = 0
    last_byte = b""
    is_binary = False

    with file.open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            hasher.update(chunk)
            size_bytes += len(chunk)

            if language is not None:
                newline_count += chunk.count(b"\n")
                last_byte = chunk[-1:]
                is_binary = is_binary or b"\0" in chunk

    line_count = None

    if language is not None and not is_binary:
        line_count = newline_count

        if size_bytes > 0 and last_byte != b"\n":
            line_count += 1

    return FileInventoryEntry(
        path=file.relative_to(root).as_posix(),
        extension=file.suffix.lower(),
        size_bytes=size_bytes,
        language=None if is_binary else language,
        line_count=line_count,
        content_hash=hasher.hexdigest(),
    )


def scan_files(
    root: Path,
    warnings: list[str] | None = None,
    *,
    exclude_directory: Path | None = None,
) -> list[FileInventoryEntry]:
    """Build a file inventory while skipping unreadable files."""
    root = root.resolve()
    inventory: list[FileInventoryEntry] = []

    for file in discover_files(root):
        if exclude_directory and file.is_relative_to(exclude_directory):
            continue
        try:
            inventory.append(analyze_file(file, root))
        except OSError as error:
            if warnings is not None:
                warnings.append(f"Unable to read {file.relative_to(root)}: {error}")

    return inventory
