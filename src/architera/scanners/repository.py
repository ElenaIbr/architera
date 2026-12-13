"""Orchestration of common and platform-specific repository scanners."""

from datetime import UTC, datetime
from pathlib import Path

from architera.models.snapshot import RepositorySnapshot
from architera.scanners.common.files import scan_files
from architera.scanners.common.git import collect_git_metadata
from architera.scanners.common.languages import collect_language_statistics
from architera.scanners.common.technologies import detect_technologies


def scan_repository(root: Path) -> RepositorySnapshot:
    """Scan a repository and produce a consolidated snapshot."""
    root = root.resolve()

    if not root.is_dir():
        raise NotADirectoryError(root)

    warnings: list[str] = []
    scanned_at = datetime.now(UTC)

    git = collect_git_metadata(root)
    files = scan_files(root, warnings)
    languages = collect_language_statistics(files)
    technologies = detect_technologies(files)

    return RepositorySnapshot(
        repository_name=root.name,
        scanned_at=scanned_at,
        git=git,
        files=files,
        languages=languages,
        technologies=technologies,
        warnings=warnings,
    )
