"""CLI smoke tests with a mocked workflow."""

import re
import subprocess
from unittest.mock import Mock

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


def test_run_help():
    result = runner.invoke(app, ["run", "--help"])
    assert result.exit_code == 0

    output = unstyle(result.output)

    assert "--debug" in output
    assert "--max-revisions" in output


def test_negative_revision_limit():
    result = runner.invoke(app, ["run", ".", "--max-revisions", "-1"])
    assert result.exit_code == 2


def test_scan_local(tmp_path):
    source = tmp_path / "sample"
    source.mkdir()
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    (source / "README.md").write_text("# Sample\n")
    output = tmp_path / "reports"
    result = runner.invoke(app, ["scan", str(source), "--output", str(output)])
    assert result.exit_code == 0, result.output
    assert (output / "sample-snapshot.json").is_file()


def test_run_success(tmp_path, monkeypatch, workflow_state):
    source = tmp_path / "sample"
    source.mkdir()
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    monkeypatch.setattr(
        "architera.cli.scan_repository", Mock(return_value=workflow_state["snapshot"])
    )
    workflow = Mock()
    workflow.run.return_value = workflow_state
    monkeypatch.setattr(
        "architera.workflow.graph.ModernizationWorkflow", Mock(return_value=workflow)
    )
    output = tmp_path / "reports"
    result = runner.invoke(
        app, ["run", str(source), "--output", str(output), "--max-revisions", "0"]
    )
    assert result.exit_code == 0, result.output
    assert "ready_for_review" in result.output
    assert len(list(output.rglob("run.json"))) == 1


def test_run_error(tmp_path, monkeypatch, snapshot):
    source = tmp_path / "sample"
    source.mkdir()
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    monkeypatch.setattr("architera.cli.scan_repository", Mock(return_value=snapshot))
    workflow = Mock()
    workflow.run.side_effect = RuntimeError("Synthetic failure")
    monkeypatch.setattr(
        "architera.workflow.graph.ModernizationWorkflow", Mock(return_value=workflow)
    )
    result = runner.invoke(app, ["run", str(source), "--output", str(tmp_path / "reports")])
    assert result.exit_code == 1
    assert "Workflow failed: RuntimeError" in result.output
    assert "--debug" in result.output


def test_revision_limit_exit_code(tmp_path, monkeypatch, workflow_state):
    source = tmp_path / "sample"
    source.mkdir()
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    workflow_state["status"] = "revision_limit_reached"
    monkeypatch.setattr(
        "architera.cli.scan_repository", Mock(return_value=workflow_state["snapshot"])
    )
    workflow = Mock()
    workflow.run.return_value = workflow_state
    monkeypatch.setattr(
        "architera.workflow.graph.ModernizationWorkflow", Mock(return_value=workflow)
    )
    result = runner.invoke(app, ["run", str(source), "--output", str(tmp_path / "reports")])
    assert result.exit_code == 2
    assert "revision_limit_reached" in result.output


def test_debug_preserves_exception(tmp_path, monkeypatch, snapshot):
    source = tmp_path / "sample"
    source.mkdir()
    subprocess.run(["git", "init", "-q", str(source)], check=True)
    monkeypatch.setattr("architera.cli.scan_repository", Mock(return_value=snapshot))
    workflow = Mock()
    workflow.run.side_effect = RuntimeError("Synthetic failure")
    monkeypatch.setattr(
        "architera.workflow.graph.ModernizationWorkflow", Mock(return_value=workflow)
    )
    result = runner.invoke(
        app, ["run", str(source), "--output", str(tmp_path / "reports"), "--debug"]
    )
    assert result.exit_code == 1
    assert isinstance(result.exception, RuntimeError)
