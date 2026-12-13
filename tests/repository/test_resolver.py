"""Tests for local and remote repository resolution."""

import subprocess
from pathlib import Path

import pytest

from architera.repository.resolver import (
    is_remote_repository,
    resolve_repository,
    resolve_repository_name,
)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("https://github.com/user/repository", True),
        ("https://github.com/user/repository.git", True),
        ("ssh://git@github.com/user/repository.git", True),
        ("/Users/example/projects/repository", False),
        ("./repository", False),
        ("~/repository", False),
    ],
)
def test_is_remote_repository(
    source: str,
    expected: bool,
) -> None:
    """Distinguish supported Git URLs from local paths."""
    assert is_remote_repository(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("https://github.com/user/Messenger", "Messenger"),
        ("https://github.com/user/Messenger.git", "Messenger"),
        ("https://github.com/user/Messenger/", "Messenger"),
        ("ssh://git@github.com/user/Messenger.git", "Messenger"),
    ],
)
def test_resolve_repository_name(
    source: str,
    expected: str,
) -> None:
    """Extract repository names from remote URLs."""
    assert resolve_repository_name(source) == expected


def test_invalid_repository_name() -> None:
    """Reject URLs without a repository name."""
    with pytest.raises(ValueError):
        resolve_repository_name("https://github.com/")


def test_resolve_local_repository(tmp_path: Path) -> None:
    """Resolve an existing local directory without modifying it."""
    repository = tmp_path / "repository"
    repository.mkdir()

    with resolve_repository(str(repository)) as root:
        assert root == repository.resolve()
        assert root.is_dir()

    assert repository.exists()


def test_missing_local_repository(tmp_path: Path) -> None:
    """Reject nonexistent local repository paths."""
    with pytest.raises(NotADirectoryError), resolve_repository(str(tmp_path / "missing")):
        pytest.fail("Missing repository should not be resolved")


def test_file_as_repository(tmp_path: Path) -> None:
    """Reject files passed as repository directories."""
    file = tmp_path / "main.py"
    file.write_text("print('Hello')", encoding="utf-8")

    with pytest.raises(NotADirectoryError), resolve_repository(str(file)):
        pytest.fail("File should not be resolved as a repository")


def test_resolve_remote_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Clone a remote repository and clean up its temporary directory."""

    def fake_clone(source: str, destination: Path) -> None:
        """Simulate cloning without network access."""
        assert source == "https://github.com/user/Messenger"

        destination.mkdir()

        (destination / "README.md").write_text(
            "# Messenger",
            encoding="utf-8",
        )

    monkeypatch.setattr(
        "architera.repository.resolver.clone_repository",
        fake_clone,
    )

    with resolve_repository("https://github.com/user/Messenger") as root:
        assert root.name == "Messenger"
        assert root.is_dir()
        assert (root / "README.md").exists()

    assert not root.exists()


def test_cleanup_after_scanning_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Remove temporary repositories even when scanning fails."""
    destinations: list[Path] = []

    def fake_clone(source: str, destination: Path) -> None:
        """Create a simulated remote repository."""
        destination.mkdir()
        destinations.append(destination)

    monkeypatch.setattr(
        "architera.repository.resolver.clone_repository",
        fake_clone,
    )

    with (
        pytest.raises(RuntimeError, match="Scanning failed"),
        resolve_repository("https://github.com/user/Messenger"),
    ):
        raise RuntimeError("Scanning failed")

    assert len(destinations) == 1
    assert not destinations[0].parent.exists()


def test_clone_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Propagate Git failures and clean up temporary directories."""
    destinations: list[Path] = []

    def fake_clone(source: str, destination: Path) -> None:
        """Simulate a failed Git clone."""
        destination.mkdir()
        destinations.append(destination)

        raise subprocess.CalledProcessError(
            returncode=128,
            cmd=["git", "clone", source],
        )

    monkeypatch.setattr(
        "architera.repository.resolver.clone_repository",
        fake_clone,
    )

    with (
        pytest.raises(subprocess.CalledProcessError),
        resolve_repository("https://github.com/user/Messenger"),
    ):
        pytest.fail("Failed clone should not yield a repository")

    assert len(destinations) == 1
    assert not destinations[0].parent.exists()
