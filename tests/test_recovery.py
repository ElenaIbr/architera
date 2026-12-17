"""Exercise the CLI against a real SQLite-backed graph with offline domain doubles."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from langgraph.graph.state import CompiledStateGraph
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
def offline(monkeypatch, workflow, nodes, tmp_path):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "example-model")
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setattr("architera.cli.create_llm", Mock())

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
    before = json.loads((directory / "run.json").read_bytes())
    assert before["last_stage"] == "refine_ticket"
    assert "permissions" in invoke("resume", str(directory)).output
    nodes.refiner.refine.assert_called_once()
    monkeypatch.setenv("OPENAI_API_KEY", "rotated-offline-token")
    result = invoke("resume", str(directory), "--allow-source-access", "--debug")
    assert result.exit_code == 0, result.output
    assert "stage=refine_ticket event=start" in result.output
    assert "stage=investigate_ticket event=start" not in result.output
    assert "Tickets are ready for human review." in result.output
    assert "Global initiatives:" not in result.output
    nodes.planner.generate.assert_called_once()
    nodes.decomposer.decompose.assert_called_once()
    nodes.scope_resolver.resolve.assert_called_once()
    nodes.investigator.investigate.assert_called_once()
    assert nodes.refiner.refine.call_count == 2
    info = json.loads((directory / "run.json").read_bytes())
    assert info["execution_status"] == "completed"
    assert info["workflow"] == "scoped"
    assert info["compatibility"] == "scoped-2/sqlite-json-1"
    assert info["human_approval_required"] is True
    assert not {"analysis.json", "analysis.md", "roadmap.json", "roadmap.md"}.intersection(
        info["exported_files"]
    )
    assert {
        "scope.json",
        "plan.json",
        "draft_tickets.json",
        "tickets.json",
        "evaluation.json",
    } <= set(info["exported_files"])
    assert invoke("resume", str(directory), "--allow-source-access").exit_code == 1
    for path in directory.iterdir():
        assert not path.stat().st_mode & 0o077
        assert KEY.encode() not in path.read_bytes()


@pytest.fixture
def failed(offline, tmp_path, nodes):
    nodes.planner.generate.side_effect = RuntimeError(KEY)
    result = invoke(*offline)
    assert "architera resume" in result.output and KEY not in result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    assert all(KEY.encode() not in f.read_bytes() for f in directory.iterdir())
    nodes.planner.generate.side_effect = None
    return directory


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("compatibility", "scoped-1/sqlite-json-1"),
        ("compatibility", "strategic-1/sqlite-json-1"),
        ("last_stage", "analyze"),
        ("last_stage", "generate_roadmap"),
    ],
)
def test_incompatible_scoped_metadata_is_read_only(failed, field, value, nodes):
    path = failed / "run.json"
    info = json.loads(path.read_bytes())
    info[field] = value
    path.write_text(json.dumps(info))
    before = {p.name: p.read_bytes() for p in failed.iterdir()}
    result = invoke("resume", str(failed), "--allow-source-access")
    assert result.exit_code == 1 and "Incompatible workflow" in result.output
    assert {p.name: p.read_bytes() for p in failed.iterdir()} == before
    nodes.planner.generate.assert_called_once()


def test_swapped_checkpoint_databases_cannot_resume(tmp_path, llm, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "offline-model")
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setattr("architera.cli.create_llm", Mock(return_value=llm))
    model = llm.with_structured_output.return_value.invoke
    model.side_effect = TimeoutError()
    (tmp_path / "sample.py").write_text("value = 1")
    databases = []
    for command in ("run", "roadmap"):
        output = tmp_path / ".architera" / command
        result = invoke(command, str(tmp_path), "-o", str(output))
        assert result.exit_code == 1 and "architera resume" in result.output
        databases.append(next(output.rglob("checkpoint.sqlite")))

    scoped, strategic = databases
    original = scoped.read_bytes()
    scoped.write_bytes(strategic.read_bytes())
    strategic.write_bytes(original)
    for database in databases:
        result = invoke("resume", str(database.parent))
        assert result.exit_code == 1 and "checkpoint" in result.output
        assert "event=start" not in result.output
    assert model.call_count == 2


@pytest.mark.parametrize("stage", ["analyze", "generate_roadmap"])
def test_scoped_rejects_strategic_next_node(failed, stage, monkeypatch, nodes):
    get_state = CompiledStateGraph.get_state

    def wrong_next(graph, config):
        return get_state(graph, config)._replace(next=(stage,))

    monkeypatch.setattr(CompiledStateGraph, "get_state", wrong_next)
    result = invoke("resume", str(failed), "--allow-source-access")
    assert result.exit_code == 1 and "checkpoint" in result.output
    nodes.planner.generate.assert_called_once()


def test_resume_rejects_inconsistent_evidence(offline, tmp_path, nodes, monkeypatch):
    nodes.refiner.refine.side_effect = TimeoutError()
    assert "architera resume" in invoke(*offline).output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    get_state = CompiledStateGraph.get_state

    def altered_evidence(graph, config):
        saved = get_state(graph, config)
        saved.values["investigations"]["T01"].evidence[0].content = "altered excerpt"
        return saved

    monkeypatch.setattr(CompiledStateGraph, "get_state", altered_evidence)
    result = invoke("resume", str(directory), "--allow-source-access", "--debug")
    assert result.exit_code == 1 and "checkpoint" in result.output
    assert "altered excerpt" not in result.output
    nodes.refiner.refine.assert_called_once()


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
    nodes.planner.generate.assert_called_once()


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
    nodes.planner.generate.assert_called_once()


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
    assert result.output.count("event=start") == 1
    assert "stage=export_reports event=start" in result.output
    nodes.scope_resolver.resolve.assert_called_once()
    nodes.planner.generate.assert_called_once()
    nodes.decomposer.decompose.assert_called_once()
    nodes.investigator.investigate.assert_called_once()
    nodes.refiner.refine.assert_called_once()
    nodes.individual_evaluator.evaluate.assert_called_once()
    nodes.batch_evaluator.evaluate.assert_called_once()
    assert len(json.loads((directory / "tickets.json").read_bytes())["tickets"]) == 1


def test_interrupt_revision(offline, tmp_path, nodes):
    nodes.individual_evaluator.evaluate.side_effect = [
        make_evaluation(issues=[make_issue(action="revise_ticket")]),
        make_evaluation(),
    ]
    nodes.refiner.refine.side_effect = [make_refined(), KeyboardInterrupt(), make_refined()]
    result = invoke(*offline, "--max-revisions", "1")
    assert result.exit_code == 130, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    metadata = directory / "run.json"
    assert json.loads(metadata.read_bytes())["execution_status"] == "interrupted"
    result = invoke("resume", str(directory), "--allow-source-access")
    assert result.exit_code == 0, result.output
    info = json.loads(metadata.read_bytes())
    assert info["revision_count"] == info["max_revisions"] == 1
    (record,) = info["revision_history"]
    assert record["ticket_id"] == "T01" and record["revision_number"] == 1
    assert record["action"] == "revise_ticket" and record["evaluation_passed"] is True
    assert nodes.refiner.refine.call_args.kwargs["feedback"] == [make_issue(action="revise_ticket")]
    nodes.investigator.investigate.assert_called_once()


def test_process_death(offline, tmp_path, nodes, state):
    script = """
import os,sys
from unittest.mock import Mock
import architera.cli as cli
from architera.models.planning.scope import ResolvedScope
from architera.workflow.graph import ScopeResolver, ScopedPlanner
cli.create_llm=Mock()
scope=ResolvedScope.model_validate_json(sys.argv[1])
ScopeResolver.resolve=lambda *a,**kw: scope
ScopedPlanner.generate=lambda *a,**kw: os._exit(77)
cli.app(args=sys.argv[2:])
"""
    result = subprocess.run(
        [sys.executable, "-c", script, state["scope"].model_dump_json(), *offline],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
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
    nodes.scope_resolver.resolve.assert_not_called()
    nodes.planner.generate.assert_called_once()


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
    nodes.planner.generate.side_effect = TimeoutError()
    result = invoke(*offline)
    assert "architera resume" in result.output, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    next(tmp_path.rglob("Screen.kt")).write_text("changed")
    git("commit", "-qam", "second")
    nodes.planner.generate.side_effect = None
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
    nodes.scope_resolver.resolve.assert_not_called()


def test_structural_consent(offline, nodes, tmp_path):
    nodes.scope_resolver.resolve.side_effect = TimeoutError()
    result = invoke(*offline, "--allow-structural-summary")
    assert "architera resume" in result.output, result.output
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    assert "permissions" in invoke("resume", str(directory), "--allow-source-access").output
    nodes.scope_resolver.resolve.side_effect = None
    result = invoke("resume", str(directory), "--allow-source-access", "--allow-structural-summary")
    assert result.exit_code == 0, result.output
    assert json.loads((directory / "run.json").read_bytes())["structural_summary_enabled"] is True


def test_no_credentials_in_request(offline, tmp_path):
    result = invoke(*offline, "--goal", KEY)
    assert result.exit_code == 1 and KEY not in result.output
    assert all(
        KEY.encode() not in path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()
    )


def test_scoped_knowledge_is_reused_only_for_planning_and_refinement(
    offline, tmp_path, nodes, monkeypatch
):
    from test_knowledge_context import build

    (tmp_path / "build.gradle").write_text("plugins { id 'com.android.application' }")
    manifest = tmp_path / "src/main/AndroidManifest.xml"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("<manifest/>")
    context = build()
    retrieve = Mock(return_value=context)
    monkeypatch.setattr("architera.cli.retrieve_knowledge", retrieve)
    nodes.refiner.refine.side_effect = [ProviderFailure("unavailable", 503), make_refined()]
    result = invoke(*offline, "--with-knowledge", "--focus", "Hilt", "--goal", "Compose")
    assert result.exit_code == 1 and "architera resume" in result.output, result.output
    request = retrieve.call_args.args[0]
    assert (request.focus, request.goal) == ("Hilt", "Compose")
    directory = next(tmp_path.rglob("checkpoint.sqlite")).parent
    retrieve.side_effect = AssertionError("must not retrieve during resume")
    assert invoke("resume", str(directory)).exit_code == 1
    resumed = invoke("resume", str(directory), "--allow-source-access")
    assert resumed.exit_code == 0, resumed.output
    retrieve.assert_called_once()
    nodes.planner.generate.assert_called_once()
    assert nodes.planner.generate.call_args.kwargs["knowledge_context"] == context
    assert nodes.refiner.refine.call_count == 2
    for call in nodes.refiner.refine.call_args_list:
        assert call.kwargs["knowledge_context"] == context
    for method in (
        nodes.scope_resolver.resolve,
        nodes.decomposer.decompose,
        nodes.investigator.investigate,
        nodes.individual_evaluator.evaluate,
        nodes.batch_evaluator.evaluate,
    ):
        method.assert_called_once()
        assert "knowledge_context" not in method.call_args.kwargs


def test_scoped_run_without_knowledge_dependencies(offline, tmp_path, monkeypatch, nodes):
    (tmp_path / "build.gradle").write_text("plugins { id 'com.android.application' }")
    for name in ("numpy", "sentence_transformers", "architera.knowledge.index"):
        monkeypatch.setitem(sys.modules, name, None)
    result = invoke(*offline)
    assert result.exit_code == 0, result.output
    assert "knowledge_context" not in nodes.planner.generate.call_args.kwargs
    assert "knowledge_context" not in nodes.refiner.refine.call_args.kwargs
    assert "knowledge_sha256" not in json.loads(next(tmp_path.rglob("run.json")).read_bytes())


def test_scoped_ticket_usage_survives_repeated_refinement(offline, tmp_path, nodes, monkeypatch):
    from architera.llm.resilience import RetryingModel
    from test_usage import response

    monkeypatch.setattr("architera.llm.resilience.time.sleep", Mock())
    provider = Mock()
    provider.invoke.side_effect = [TimeoutError(), response(), response()]
    model = RetryingModel(provider, 1)

    def refine(ticket, **kwargs):
        model.invoke("private-prompt")
        return make_refined(ticket)

    nodes.refiner.refine.side_effect = refine
    nodes.individual_evaluator.evaluate.side_effect = [
        make_evaluation(issues=[make_issue(action="revise_ticket")]),
        make_evaluation(),
    ]
    result = invoke(*offline, "--max-revisions", "1")
    assert result.exit_code == 0, result.output
    path = next(tmp_path.rglob("usage.json"))
    data = json.loads(path.read_text())
    row = data["by_ticket"]["T01"]
    assert row == data["by_stage"]["refine_ticket"] == data["overall"]
    assert row["provider_attempts"] == 3 and row["logical_calls"] == 2
    assert row["retries"] == row["failed_attempts"] == 1
    assert row["total_tokens"] == 28 and row["availability"] == "partial"
    assert "T01" in path.with_suffix(".md").read_text()
    assert "private-" not in path.read_text()
    assert {"usage.json", "usage.md"} <= set(
        json.loads((path.parent / "run.json").read_text())["exported_files"]
    )
