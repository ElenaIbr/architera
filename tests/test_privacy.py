"""Repository inputs and context boundaries with synthetic data only."""

import subprocess
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from architera.cli import app
from architera.context.builder import build_context_json
from architera.repository.resolver import RepositoryURLError, clone_repository
from architera.scanners.repository import scan_repository


@pytest.mark.parametrize(
    "source",
    [
        "https://synthetic-secret@example.org/repo.git",
        "https://user:synthetic-secret@example.org/repo.git",
        "ssh://git:synthetic-secret@example.org/repo.git",
        "https://example.org/repo.git?token=synthetic-secret",
        "https://example.org/repo.git#synthetic-secret",
        "https://synthetic-secret@[bad/repo.git",
        "https:/synthetic-secret@example.org/repo.git",
    ],
)
def test_credentials_rejected_before_clone(source, monkeypatch, tmp_path):
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RepositoryURLError) as caught:
        clone_repository(source, tmp_path)
    assert "synthetic-secret" not in str(caught.value)
    for args in (["scan", source], ["run", source, "--debug"]):
        result = CliRunner().invoke(app, args)
        assert result.exit_code == 1
        assert "SSH" in result.output
        assert "synthetic-secret" not in result.output
    run.assert_not_called()


def test_ssh_user_and_port_preserved(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    source = "ssh://git@example.org:2222/org/repo.git"
    clone_repository(source, tmp_path)
    assert source in run.call_args.args[0]


@pytest.mark.parametrize("use_git", [True, False])
def test_inventory_and_context_privacy(tmp_path, use_git):
    nested = tmp_path / "app"
    nested.mkdir()
    for name in (
        ".env",
        ".env.local",
        "local.properties",
        "credentials.json",
        "id_rsa",
        "signing.jks",
        "private.pem",
        "private.key",
        ".netrc",
    ):
        (nested / name).write_text("synthetic-secret")
    (nested / "AndroidManifest.xml").write_text("<manifest/>")
    (nested / "build.gradle").write_text('plugins { id "com.android.application" }')
    (nested / "Main.kt").write_text("// synthetic-source-marker\nclass Main : Activity()")
    if use_git:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        subprocess.run(["git", "add", "-f", "app"], cwd=tmp_path, check=True)
    snapshot = scan_repository(tmp_path)
    assert {file.path for file in snapshot.files} == {
        "app/AndroidManifest.xml",
        "app/Main.kt",
        "app/build.gradle",
    }
    context = build_context_json(snapshot)
    assert "app/Main.kt" in context
    assert "synthetic-source-marker" not in context
    assert "synthetic-secret" not in context
    assert "content_hash" not in context
    assert all(file.content_hash and file.content_hash not in context for file in snapshot.files)
