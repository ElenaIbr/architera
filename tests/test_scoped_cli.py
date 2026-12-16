"""Tests for the scoped modernization CLI."""

import logging
from contextlib import contextmanager
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from architera.cli import app
from architera.models.snapshot import RepositorySnapshot
from test_cli import unstyle
from test_scoped_workflow_nodes import state as state

runner = CliRunner()


@pytest.fixture
def cli_environment(monkeypatch, state):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-offline-secret")
    monkeypatch.setattr("architera.cli.create_llm", Mock())
    snapshot = RepositorySnapshot(
        repository_name="test-repository",
        scanned_at="2026-01-01T00:00:00Z",
        git=None,
        files=[],
        languages=[],
        technologies=[],
        android=None,
        warnings=[],
    )

    lifecycle = {"active": False}

    @contextmanager
    def resolve_repository(source):
        lifecycle["active"] = True

        try:
            yield state["repository_root"]
        finally:
            lifecycle["active"] = False

    result = dict(state)
    result["snapshot"] = snapshot
    result["status"] = "ready_for_review"
    result["termination_reason"] = "Evaluation passed."

    workflow = Mock()

    def run(**kwargs):
        assert lifecycle["active"]
        assert kwargs["repository_root"].is_dir()
        return result

    workflow.run.side_effect = run

    exporter = Mock()
    exporter.export.return_value = []

    monkeypatch.setattr(
        "architera.cli.resolve_repository",
        resolve_repository,
    )

    monkeypatch.setattr(
        "architera.cli.scan_repository",
        Mock(return_value=snapshot),
    )

    monkeypatch.setattr(
        "architera.workflow.recovery.ScopedModernizationWorkflow",
        Mock(return_value=workflow),
    )

    monkeypatch.setattr(
        "architera.cli.ScopedReportExporter",
        Mock(return_value=exporter),
    )

    return {
        "workflow": workflow,
        "exporter": exporter,
        "result": result,
        "lifecycle": lifecycle,
    }


def invoke(tmp_path, *arguments):
    return runner.invoke(
        app,
        [
            "run",
            ".",
            "--output",
            str(tmp_path / "reports"),
            *arguments,
        ],
    )


def test_default_request(cli_environment, tmp_path):
    result = invoke(tmp_path)

    assert result.exit_code == 0

    kwargs = cli_environment["workflow"].run.call_args.kwargs

    request = kwargs["request"]

    assert request.focus is None
    assert request.goal is None
    assert request.max_tickets == 5
    assert request.allow_supporting_changes is True

    assert kwargs["max_revisions"] == 2
    assert kwargs["allow_source_access"] is False


def test_passes_scoped_options(cli_environment, tmp_path):
    result = invoke(
        tmp_path,
        "--focus",
        "Patient Cases",
        "--goal",
        "Migrate to Compose",
        "--max-tickets",
        "3",
        "--max-revisions",
        "4",
        "--allow-source-access",
        "--no-supporting-changes",
    )

    assert result.exit_code == 0

    kwargs = cli_environment["workflow"].run.call_args.kwargs

    request = kwargs["request"]

    assert request.focus == "Patient Cases"
    assert request.goal == "Migrate to Compose"
    assert request.max_tickets == 3
    assert request.allow_supporting_changes is False

    assert kwargs["max_revisions"] == 4
    assert kwargs["allow_source_access"] is True


def test_repository_remains_available_during_workflow(
    cli_environment,
    tmp_path,
):
    result = invoke(tmp_path)

    assert result.exit_code == 0

    cli_environment["workflow"].run.assert_called_once()

    assert cli_environment["lifecycle"]["active"] is False


def test_exports_workflow_result(cli_environment, tmp_path):
    result = invoke(tmp_path)

    assert result.exit_code == 0

    kwargs = cli_environment["exporter"].export.call_args.kwargs

    assert kwargs["state"] == cli_environment["result"]

    assert (kwargs["output_dir"] / "snapshot.json").is_file()


def test_preserves_snapshot_on_workflow_failure(
    cli_environment,
    tmp_path,
):
    workflow = cli_environment["workflow"]
    workflow.run.side_effect = RuntimeError("Provider failure.")

    result = invoke(tmp_path)

    assert result.exit_code == 1

    assert "Workflow failed: internal" in result.output
    assert "--debug" in result.output
    assert "Provider failure." not in result.output

    snapshots = list((tmp_path / "reports").rglob("snapshot.json"))

    assert len(snapshots) == 1

    cli_environment["exporter"].export.assert_not_called()


@pytest.mark.parametrize(
    ("status", "expected_code"),
    [
        ("ready_for_review", 0),
        ("no_actionable_changes", 0),
        ("source_access_required", 2),
        ("unresolved_scope", 2),
        ("human_review_required", 2),
        ("revision_limit_reached", 2),
    ],
)
def test_terminal_exit_codes(
    cli_environment,
    tmp_path,
    status,
    expected_code,
):
    cli_environment["result"]["status"] = status

    result = invoke(tmp_path)

    assert result.exit_code == expected_code

    cli_environment["exporter"].export.assert_called_once()


@pytest.mark.parametrize(
    "arguments",
    [
        ["--max-tickets", "0"],
        ["--max-revisions", "-1"],
    ],
)
def test_rejects_invalid_budgets(
    cli_environment,
    tmp_path,
    arguments,
):
    result = invoke(tmp_path, *arguments)

    assert result.exit_code == 2

    cli_environment["workflow"].run.assert_not_called()


def test_scoped_help():
    result = runner.invoke(app, ["run", "--help"])

    assert result.exit_code == 0

    output = unstyle(result.output)
    assert "--focus" in output
    assert "--goal" in output


def test_progress_levels_and_failure_privacy(tmp_path, cli_environment):
    normal = invoke(tmp_path)
    assert "INFO stage=scan_repository event=start" in normal.output
    assert "stage=export_reports event=complete" in normal.output
    assert "DEBUG" not in normal.output
    assert "\x1b[" not in normal.output
    debug = invoke(tmp_path, "--debug")
    assert "DEBUG" in debug.output
    cli_environment["workflow"].run.side_effect = RuntimeError("private-provider-details")
    failure = invoke(tmp_path, "--debug")
    assert failure.exit_code == 1 and "DEBUG" in failure.output
    assert "private-provider-details" not in failure.output


@pytest.mark.parametrize("env", ["CI", "NO_COLOR", "stdout", "stderr", "dumb"])
def test_plain_progress_even_when_color_forced(monkeypatch, env):
    import sys

    from architera.cli import _progress_handler

    for key in ("CI", "NO_COLOR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setenv("TERM", "dumb" if env == "dumb" else "xterm")
    if env in {"CI", "NO_COLOR"}:
        monkeypatch.setenv(env, "1")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: env != "stdout")
    monkeypatch.setattr(sys.stderr, "isatty", lambda: env != "stderr")
    handler = _progress_handler("run")
    try:
        assert isinstance(handler, logging.StreamHandler)
    finally:
        handler.close()


def test_interactive_progress_renders_and_cleans_up(monkeypatch, capsys):
    import sys

    from architera.cli import _with_progress
    from architera.workflow.progress import logger, progress, stage
    from test_investigation import make_ticket
    from test_scoped_evaluation import make_issue

    for key in ("CI", "NO_COLOR", "TTY_COMPATIBLE", "TTY_INTERACTIVE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    before = (logger.level, logger.propagate, list(logger.handlers))

    @_with_progress
    def run(debug):
        @progress
        def select_ticket(state):
            return {"current_ticket_id": "T01"}

        @progress
        def schedule_revision(state):
            return {
                "revision_actions": {"T01": "reinvestigate"},
                "revision_feedback": {"T01": [make_issue(description="hidden feedback")]},
            }

        state = dict(
            current_ticket_id=None,
            revision_count=1,
            max_revisions=2,
            draft_batch=Mock(tickets=[make_ticket()]),
            revision_actions={},
        )
        select_ticket(state)
        schedule_revision(state)
        with stage("evaluate_ticket", ticket_id="T01") as metrics:
            metrics.update(passed=True, errors=0, warnings=0)
        with stage("evaluate_batch") as metrics:
            metrics.update(passed=False, errors=1, warnings=1)
        with stage("finalize") as metrics:
            metrics.update(status="human_review_required")
        with stage("investigate_ticket", ticket_id="private-credential"):
            raise RuntimeError("sensitive provider message")

    with pytest.raises(RuntimeError):
        run(debug=True)
    output = capsys.readouterr().err
    assert "ArchItera" in output and "Scoped modernization" in output
    assert "DEBUG" in output
    assert "Ticket evaluation" in output and "T01" in output and "Passed" in output
    assert "revisions 1/2" in output and "Human review required" in output
    assert "Reinvestigate T01" in output and "hidden feedback" not in output
    assert make_ticket().title in output
    assert "evaluate_ticket" not in output
    assert "1 error" in output and "1 warning" in output
    for ansi in ("32", "33", "31", "36"):
        assert f"\x1b[{ansi}m" in output
    assert "private-credential" not in output and "sensitive provider message" not in output
    assert "\x1b[?25l" in output and "\x1b[?25h" in output
    assert output.count("\x1b[?25l") == output.count("\x1b[?25h")
    assert (logger.level, logger.propagate, logger.handlers) == before


@pytest.mark.parametrize("summary", [True, False])
@pytest.mark.parametrize("source", [True, False])
def test_structural_summary_and_source_permissions_are_independent(
    cli_environment, tmp_path, summary, source
):
    options = []
    if summary:
        options.append("--allow-structural-summary")
    if source:
        options.append("--allow-source-access")
    result = invoke(tmp_path, *options)
    assert result.exit_code == 0
    assert cli_environment["workflow"].run.call_args.kwargs["allow_structural_summary"] is summary
    assert cli_environment["workflow"].run.call_args.kwargs["allow_source_access"] is source


@pytest.mark.parametrize("summary", [False, True])
def test_scoped_cli_plans_without_strategic_components(monkeypatch, tmp_path, state, llm, summary):
    import json
    import re

    from architera.models.planning.plan import ScopedModernizationPlan
    from architera.models.planning.scope import ResolvedScope
    from architera.models.ticket.draft_batch import DraftTicketBatch

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "offline-model")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-offline-secret")
    monkeypatch.setattr("architera.cli.create_llm", Mock(return_value=llm))
    for component in ("ArchitectureAnalyzer", "RoadmapGenerator"):
        monkeypatch.setattr(
            f"architera.workflow.graph.{component}",
            Mock(side_effect=pytest.fail.Exception(f"Unexpected strategic component: {component}")),
        )

    (tmp_path / "build.gradle").write_text("plugins { id 'com.android.application' }")
    (tmp_path / "AndroidManifest.xml").write_text("<manifest/>")
    src = tmp_path / "src/main"
    src.mkdir(parents=True)
    (src / "Private.kt").write_text('class PrivateSymbol { val value = "private-literal" }')
    responses = {
        ResolvedScope: state["scope"],
        ScopedModernizationPlan: state["plan"],
        DraftTicketBatch: state["draft_batch"],
    }
    prompts = []

    def structured(schema, **kwargs):
        def answer(messages):
            prompts.append(messages[-1].content)
            return responses[schema]

        return Mock(invoke=answer)

    llm.with_structured_output.side_effect = structured
    options = ["--allow-structural-summary"] if summary else []
    result = runner.invoke(
        app, ["run", str(tmp_path), "-o", str(tmp_path / ".architera"), *options]
    )
    assert result.exit_code == 2, result.output
    assert "Source investigation requires --allow-source-access" in result.output
    assert "will be sent to the configured LLM" not in result.output
    assert "roadmap is ready" not in result.output
    assert "Architecture areas assessed" not in result.output
    assert re.findall(r"stage=(\w+) event=start", result.output) == [
        "scan_repository",
        "resolve_scope",
        "generate_plan",
        "decompose_tickets",
        "finalize",
        "export_reports",
    ]
    assert len(prompts) == 3
    for prompt in prompts:
        for forbidden in (
            "structural_summary",
            "PrivateSymbol",
            "private-literal",
            "<architecture_analysis>",
            "<modernization_roadmap>",
        ):
            assert forbidden not in prompt
    llm.bind_tools.assert_not_called()
    directory = next(tmp_path.rglob("run.json")).parent
    assert "PrivateSymbol" in (directory / "snapshot.json").read_text()
    info = json.loads((directory / "run.json").read_bytes())
    assert info["structural_summary_enabled"] is summary
    assert info["source_access_enabled"] is False
    assert info["human_approval_required"] is True
    assert info["workflow"] == "scoped" and info["status"] == "source_access_required"
