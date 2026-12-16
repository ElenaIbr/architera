"""Exercise the CLI against a real SQLite-backed graph with offline domain doubles."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from architera.cli import app
from architera.llm.resilience import ProviderFailure
from architera.repository.resolver import RepositoryURLError, resolve_repository
from architera.workflow.checkpoint import locked_directory
from architera.workflow.graph import ScopedModernizationWorkflow, build_scoped_workflow
from test_scoped_evaluation import make_evaluation, make_issue, make_refined
from test_scoped_workflow_integration import workflow as workflow
from test_scoped_workflow_nodes import nodes as nodes
from test_scoped_workflow_nodes import state as state

KEY = "synthetic-credential-for-tests"


@pytest.fixture
def offline(monkeypatch, workflow, nodes, analysis, roadmap, tmp_path):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "example-model")
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setattr("architera.cli.create_llm", Mock())
    nodes.analyzer.analyze.return_value = analysis
    nodes.roadmap_generator.generate.return_value = roadmap

    def build(llm, checkpointer):
        instance = ScopedModernizationWorkflow.__new__(ScopedModernizationWorkflow)
        instance.graph = build_scoped_workflow(nodes, checkpointer=checkpointer)
        return instance

    monkeypatch.setattr("architera.workflow.recovery.ScopedModernizationWorkflow", build)
    return [
        "run",
        str(tmp_path),
        "-o",
        str(tmp_path / "custom reports"),
        "--allow-source-access",
        "--debug",
    ]


def invoke(*args):
    return CliRunner().invoke(app, list(args))


def test_resume(offline, tmp_path, nodes, monkeypatch):
    nodes.refiner.refine.side_effect = [
        ProviderFailure("unavailable", 503, exhausted=True),
        make_refined(),
    ]
    result = invoke(*offline)
    assert "HTTP 503" in result.output, result.output
    assert "architera resume" in result.output, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    monkeypatch.setenv("OPENAI_API_KEY", "rotated-offline-token")
    result = invoke("resume", str(directory), "--allow-source-access", "--debug")
    assert result.exit_code == 0, result.output
    nodes.analyzer.analyze.assert_called_once()
    nodes.roadmap_generator.generate.assert_called_once()
    nodes.scope_resolver.resolve.assert_called_once()
    nodes.investigator.investigate.assert_called_once()
    assert nodes.refiner.refine.call_count == 2
    info = json.loads((directory / "run.json").read_bytes())
    assert info["execution_status"] == "completed"
    assert info["workflow"] == "scoped"
    assert {"analysis.json", "roadmap.json", "scope.json", "tickets.json"} <= set(
        info["exported_files"]
    )
    assert invoke("resume", str(directory), "--allow-source-access").exit_code == 1
    for path in directory.iterdir():
        assert not path.stat().st_mode & 0o077
        assert KEY.encode() not in path.read_bytes()


@pytest.fixture
def failed(offline, tmp_path, nodes):
    nodes.roadmap_generator.generate.side_effect = RuntimeError(KEY)
    result = invoke(*offline)
    assert "architera resume" in result.output and KEY not in result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    assert all(KEY.encode() not in f.read_bytes() for f in directory.iterdir())
    nodes.roadmap_generator.generate.side_effect = None
    return directory


def test_consent_and_config(failed, monkeypatch, nodes):
    for flags in [
        [],
        ["--allow-structural-summary"],
        ["--allow-source-access", "--allow-structural-summary"],
    ]:
        assert "permissions" in invoke("resume", str(failed), *flags).output
    for field in ["LLM_MODEL", "LLM_PROVIDER", "LLM_TEMPERATURE"]:
        with monkeypatch.context() as patch:
            patch.setenv("ANTHROPIC_API_KEY", "other-offline-credential")
            patch.setenv(
                field,
                {"LLM_MODEL": "new", "LLM_PROVIDER": "anthropic", "LLM_TEMPERATURE": "0.4"}[field],
            )
            assert "original" in invoke("resume", str(failed), "--allow-source-access").output
    nodes.roadmap_generator.generate.assert_called_once()


@pytest.mark.parametrize(
    "damage", ["version", "snapshot", "database", "link", "mode", "missing", "change", "request"]
)
def test_invalid_resume(failed, tmp_path, nodes, damage):
    metadata = failed / "run.json"
    db = failed / "checkpoint.sqlite"
    directory = failed
    if damage in {"version", "request", "missing"}:
        data = json.loads(metadata.read_bytes())
        if damage == "version":
            data["compatibility"] = "unknown"
        elif damage == "request":
            data["request"]["max_tickets"] += 1
        else:
            data["source"] = str(tmp_path / "gone")
        metadata.write_text(json.dumps(data))
    elif damage == "snapshot":
        (failed / "snapshot.json").write_text("{}")
    elif damage == "mode":
        db.chmod(0o644)
    elif damage == "link":
        directory = tmp_path / "link"
        directory.symlink_to(failed, target_is_directory=True)
    elif damage == "database":
        db.write_bytes(b"corrupt")
    else:
        next(tmp_path.rglob("Screen.kt")).write_text("changed")
    result = invoke("resume", str(directory), "--allow-source-access", "--debug")
    assert result.exit_code == 1 and "architera resume" not in result.output
    nodes.roadmap_generator.generate.assert_called_once()


def test_lock(failed):
    with locked_directory(failed):
        assert "already in use" in invoke("resume", str(failed), "--allow-source-access").output


def test_isolated_runs_and_manual_review(offline, tmp_path):
    offline.remove("--allow-source-access")
    for _ in range(2):
        result = invoke(*offline)
        assert result.exit_code == 2, result.output
    runs = [json.loads(path.read_bytes()) for path in tmp_path.rglob("run.json")]
    assert len({run["run_id"] for run in runs}) == 2
    assert len(list(tmp_path.rglob("checkpoint.sqlite"))) == 2
    assert all(
        run["execution_status"] == "requires_review" and run["status"] == "source_access_required"
        for run in runs
    )


def test_export_retry_only(offline, tmp_path, nodes, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(
            "architera.export.strategic_exporter.atomic_write",
            Mock(side_effect=OSError()),
        )
        result = invoke(*offline)
        assert "architera resume" in result.output, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    assert json.loads((directory / "run.json").read_bytes())["execution_status"] == "failed"
    result = invoke("resume", str(directory), "--allow-source-access")
    assert result.exit_code == 0, result.output
    nodes.batch_evaluator.evaluate.assert_called_once()
    assert len(json.loads((directory / "tickets.json").read_bytes())["tickets"]) == 1


def test_interrupt_revision(offline, tmp_path, nodes):
    nodes.individual_evaluator.evaluate.side_effect = [
        make_evaluation(issues=[make_issue(action="revise_ticket")]),
        make_evaluation(),
    ]
    nodes.refiner.refine.side_effect = [make_refined(), KeyboardInterrupt(), make_refined()]
    result = invoke(*offline)
    assert result.exit_code == 130, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    metadata = directory / "run.json"
    assert json.loads(metadata.read_bytes())["execution_status"] == "interrupted"
    result = invoke("resume", str(directory), "--allow-source-access")
    assert result.exit_code == 0, result.output
    assert json.loads(metadata.read_bytes())["revision_count"] == 1
    nodes.investigator.investigate.assert_called_once()


def test_process_death(offline, tmp_path, nodes):
    script = """
import os,sys
from pathlib import Path
from unittest.mock import Mock
import architera.cli as cli
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.workflow.graph import ArchitectureAnalyzer, RoadmapGenerator
cli.create_llm=Mock()
analysis=ArchitectureAnalysis.model_validate_json(Path(sys.argv[1]).read_bytes())
ArchitectureAnalyzer.analyze=lambda *a,**kw: analysis
RoadmapGenerator.generate=lambda *a,**kw: os._exit(77)
cli.app(args=sys.argv[2:])
"""
    fixture = Path(__file__).parent / "fixtures" / "analysis.json"
    result = subprocess.run(
        [sys.executable, "-c", script, str(fixture), *offline],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(fixture.parents[2] / "src"),
            "LLM_PROVIDER": "openai",
            "LLM_MODEL": "example-model",
            "OPENAI_API_KEY": KEY,
        },
        timeout=30,
    )
    assert result.returncode == 77
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    result = invoke("resume", str(directory), "--allow-source-access")
    assert result.exit_code == 0, result.output
    nodes.analyzer.analyze.assert_not_called()


def test_remote_restore(offline, tmp_path, monkeypatch, nodes):
    url = "https://example.invalid/repo.git"

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
            cwd=tmp_path,
            text=True,
        ).strip()

    git("init", "-q")
    git("add", "feature")
    git("commit", "-qm", "first")
    revision = git("rev-parse", "HEAD")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{tmp_path.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", url)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    offline[1] = url
    nodes.roadmap_generator.generate.side_effect = TimeoutError()
    result = invoke(*offline)
    assert "architera resume" in result.output, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    next(tmp_path.rglob("Screen.kt")).write_text("changed")
    git("commit", "-qam", "second")
    nodes.roadmap_generator.generate.side_effect = None
    result = invoke("resume", str(directory), "--allow-source-access", "--debug")
    assert result.exit_code == 0, result.output
    assert git("rev-parse", "HEAD") != revision
    assert json.loads((directory / "run.json").read_bytes())["commit_sha"] == revision
    for bad in ["invalid", "f" * 40]:
        with pytest.raises(RepositoryURLError), resolve_repository(url, revision=bad):
            pytest.fail("Unknown revision accepted")


def test_checkpoint_codec(tmp_path, snapshot):
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from architera.workflow.checkpoint import RecoveryError, StateJSON

    serde = StateJSON(tmp_path, snapshot, b"run", (KEY.encode(),))
    messages = [
        HumanMessage(content="request"),
        AIMessage(content="response"),
        ToolMessage(content="result", tool_call_id="call-1"),
    ]
    assert serde.loads_typed(serde.dumps_typed(messages)) == messages
    for secret in [KEY, "Authorization: Bearer synthetic-secret", "X-API-Key: synthetic-secret"]:
        with pytest.raises(RecoveryError):
            serde.dumps_typed(HumanMessage(content=secret))
    with pytest.raises(RecoveryError):
        serde.loads_typed(("pickle", b"untrusted"))
    with pytest.raises(RecoveryError):
        serde.dumps_typed(Mock())


def test_checkpoint_init_failure(offline, tmp_path, monkeypatch, nodes):
    import sqlite3

    monkeypatch.setattr(
        "architera.workflow.checkpoint.sqlite3.connect",
        Mock(side_effect=sqlite3.OperationalError(KEY)),
    )
    result = invoke(*offline)
    assert result.exit_code == 1 and "No usable checkpoint" in result.output
    assert KEY not in result.output and "architera resume" not in result.output
    metadata = json.loads(next(tmp_path.rglob("run.json")).read_bytes())
    assert metadata["failure_category"] == "checkpoint" and metadata["execution_status"] == "failed"
    nodes.analyzer.analyze.assert_not_called()


def test_structural_consent(offline, nodes, tmp_path):
    nodes.analyzer.analyze.side_effect = TimeoutError()
    result = invoke(*offline, "--allow-structural-summary")
    assert "architera resume" in result.output, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    assert "permissions" in invoke("resume", str(directory), "--allow-source-access").output
    nodes.analyzer.analyze.side_effect = None
    result = invoke("resume", str(directory), "--allow-source-access", "--allow-structural-summary")
    assert result.exit_code == 0, result.output
    assert nodes.analyzer.analyze.call_args.kwargs["allow_structural_summary"]


def test_no_credentials_in_request(offline, tmp_path):
    result = invoke(*offline, "--goal", KEY)
    assert result.exit_code == 1 and KEY not in result.output
    assert all(
        KEY.encode() not in path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()
    )
