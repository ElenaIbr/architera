"""CLI command registration and local scan smoke tests."""

import re
import subprocess

from typer.main import get_command
from typer.testing import CliRunner

from architera.cli import app

runner = CliRunner()


def unstyle(text: str) -> str:
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)


def test_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0

    output = unstyle(result.output)

    assert "scan" in output
    assert "run" in output


def test_only_supported_commands_are_registered():
    assert set(get_command(app).commands) == {"scan", "roadmap", "run", "resume", "knowledge"}
    assert set(get_command(app).commands["knowledge"].commands) == {"sync"}


def test_scan_local(tmp_path):
    source = tmp_path / "sample"
    source.mkdir()
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    (source / "README.md").write_text("# Sample\n")
    output = tmp_path / "reports"
    result = runner.invoke(app, ["scan", str(source), "--output", str(output)])
    assert result.exit_code == 0, result.output
    assert (output / "sample-snapshot.json").is_file()
