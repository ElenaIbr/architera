"""Git repository detection and version metadata collection."""

import subprocess
from pathlib import Path

from architera.models.git import GitMetadata


def run_git(root: Path, *args: str) -> str:
    """Execute a Git command and return its standard output."""
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return result.stdout.strip()


def is_git_repository(root: Path) -> bool:
    """Check whether the directory is the root of a Git repository."""
    try:
        git_root = run_git(root, "rev-parse", "--show-toplevel")
        return Path(git_root).resolve() == root.resolve()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def collect_git_metadata(root: Path) -> GitMetadata | None:
    """Collect Git revision and working tree information."""
    if not is_git_repository(root):
        return None

    try:
        branch = run_git(root, "symbolic-ref", "--short", "HEAD")
    except subprocess.CalledProcessError:
        branch = None

    try:
        commit_sha = run_git(root, "rev-parse", "--verify", "HEAD")
    except subprocess.CalledProcessError:
        commit_sha = None

    status = run_git(root, "status", "--porcelain")

    return GitMetadata(
        branch=branch,
        commit_sha=commit_sha,
        is_dirty=bool(status),
    )
