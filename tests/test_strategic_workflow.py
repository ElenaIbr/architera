"""Offline roadmap CLI tests with real scanning, graph, SQLite and report publication."""

import json
import re
import sqlite3
from contextlib import closing
from unittest.mock import Mock

import pytest
from langgraph.graph.state import CompiledStateGraph
from typer.testing import CliRunner

from architera.cli import app
from architera.export import strategic_exporter
from architera.llm.resilience import ProviderFailure
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.roadmap.roadmap import ModernizationRoadmap
from architera.workflow.recovery import STRATEGIC_VERSION, VERSION

REPORTS = {
    "snapshot.json",
    "analysis.json",
    "analysis.md",
    "roadmap.json",
    "roadmap.md",
    "run.json",
}
SUMMARY = "--allow-structural-summary"
KEY = "synthetic-strategic-credential"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "sample"
    src = root / "src/main"
    src.mkdir(parents=True)
    (root / "build.gradle").write_text("plugins { id 'com.android.application' }")
    (src / "AndroidManifest.xml").write_text("<manifest/>")
    (src / "Hub.kt").write_text('class PrivateSymbol { val name = "private-literal" }')
    return root


@pytest.fixture
def models(monkeypatch, llm, analysis, roadmap):
    for component in (
        "ScopeResolver",
        "ScopedPlanner",
        "TicketDecomposer",
        "InvestigationAgent",
        "TicketRefiner",
        "IndividualTicketEvaluator",
        "BatchEvaluator",
    ):
        monkeypatch.setattr(
            f"architera.workflow.graph.{component}",
            Mock(side_effect=pytest.fail.Exception(f"Unexpected scoped component: {component}")),
        )
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "offline-model")
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setattr("architera.cli.create_llm", Mock(return_value=llm))
    responses = {ArchitectureAnalysis: Mock(), ModernizationRoadmap: Mock()}
    responses[ArchitectureAnalysis].invoke.return_value = analysis
    responses[ModernizationRoadmap].invoke.return_value = roadmap
    llm.with_structured_output.side_effect = responses.__getitem__
    yield responses[ArchitectureAnalysis].invoke, responses[ModernizationRoadmap].invoke
    llm.bind_tools.assert_not_called()


def invoke(*args):
    return CliRunner().invoke(app, list(map(str, args)))


def start(project, *flags):
    output = project.parent / "custom reports"
    result = invoke("roadmap", project, "-o", output, *flags)
    assert KEY not in result.output
    (directory,) = (output / project.name).iterdir()
    return result, directory


def metadata(directory):
    return json.loads((directory / "run.json").read_bytes())


def stages(result):
    return re.findall(r"stage=(\w+) event=start", result.output)


@pytest.mark.parametrize("authorized", [False, True])
def test_roadmap(project, models, analysis, roadmap, authorized):
    analyze, generate = models
    result, directory = start(project, *([SUMMARY] if authorized else []))
    assert result.exit_code == 0, result.output
    assert "Modernization roadmap is ready for human review." in result.output
    assert stages(result) == ["scan_repository", "analyze", "generate_roadmap", "export_reports"]
    analyze.assert_called_once()
    generate.assert_called_once()
    prompt = analyze.call_args.args[0][-1].content
    assert ("structural_summary" in prompt) == authorized
    roadmap_prompt = generate.call_args.args[0][-1].content
    assert "structural_summary" not in roadmap_prompt
    supplied = json.loads(
        roadmap_prompt.split("<architecture_analysis>")[1].split("</architecture_analysis>")[0]
    )
    assert supplied == analysis.model_dump(
        mode="json", exclude={"strengths", "modernization_areas"}
    )
    for private in ("PrivateSymbol", "private-literal", KEY):
        assert private not in prompt + roadmap_prompt + result.output

    info = metadata(directory)
    assert info["workflow"] == "strategic"
    assert info["compatibility"] == STRATEGIC_VERSION == "strategic-1/sqlite-json-1"
    assert info["run_id"] == directory.name
    assert info["repository_name"] == project.name
    assert info["execution_status"] == "completed"
    assert info["status"] == "ready_for_review"
    assert info["source_access_enabled"] is False
    assert info["structural_summary_enabled"] is authorized
    assert info["request"] is None and info["max_revisions"] is None
    assert info["human_approval_required"] is True
    assert info["architecture_area_count"] == len(analysis.area_assessments)
    assert info["finding_count"] == len(analysis.findings)
    assert info["roadmap_phase_count"] == len(roadmap.phases)
    assert info["roadmap_initiative_count"] == sum(len(p.initiatives) for p in roadmap.phases)
    assert set(info["exported_files"]) == REPORTS
    assert {p.name for p in directory.iterdir()} == REPORTS | {"checkpoint.sqlite"}
    for name, model in (("analysis", analysis), ("roadmap", roadmap)):
        assert json.loads((directory / f"{name}.json").read_bytes()) == model.model_dump(
            mode="json"
        )
        assert (directory / f"{name}.md").read_text().startswith("# ")
    for path in directory.iterdir():
        assert not path.stat().st_mode & 0o077
        assert KEY.encode() not in path.read_bytes()
    with closing(
        sqlite3.connect((directory / "checkpoint.sqlite").as_uri() + "?mode=ro", uri=True)
    ) as db:
        assert db.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall() == [
            (directory.name,)
        ]


@pytest.fixture
def failed(project, models):
    _, generate = models
    generate.side_effect = ProviderFailure("unavailable", 503, exhausted=True)
    result, directory = start(project, SUMMARY)
    assert result.exit_code == 1 and "HTTP 503" in result.output
    assert "architera resume" in result.output and SUMMARY in result.output
    assert metadata(directory)["last_stage"] == "generate_roadmap"
    assert metadata(directory)["execution_status"] == "failed"
    generate.side_effect = None
    return directory


def test_resume_generation(failed, models):
    analyze, generate = models
    result = invoke("resume", failed, SUMMARY)
    assert result.exit_code == 0, result.output
    assert stages(result) == ["generate_roadmap", "export_reports"]
    analyze.assert_called_once()
    assert generate.call_count == 2
    assert metadata(failed)["workflow"] == "strategic"
    assert metadata(failed)["execution_status"] == "completed"
    assert set(metadata(failed)["exported_files"]) == REPORTS


@pytest.mark.parametrize(
    "stage", ["analyze", "generate_roadmap", "resolve_scope", "evaluate_batch"]
)
def test_reject_inconsistent_strategic_stage(failed, models, monkeypatch, roadmap, stage):
    get_state = CompiledStateGraph.get_state

    def inconsistent_state(graph, config):
        saved = get_state(graph, config)
        assert saved.next == ("generate_roadmap",) and "analysis" in saved.values
        if stage != "generate_roadmap":
            return saved._replace(next=(stage,))
        return saved._replace(values={**saved.values, "roadmap": roadmap})

    monkeypatch.setattr(CompiledStateGraph, "get_state", inconsistent_state)
    result = invoke("resume", failed, SUMMARY)
    assert result.exit_code == 1 and "checkpoint" in result.output
    assert not stages(result)
    for model in models:
        model.assert_called_once()


def test_resume_publication(project, models, monkeypatch):
    analyze, generate = models
    write = strategic_exporter.atomic_write

    def fail_mid_export(path, data):
        if path.name == "roadmap.json":
            raise OSError(KEY)
        write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(strategic_exporter, "atomic_write", fail_mid_export)
        result, directory = start(project)
    assert result.exit_code == 1 and "architera resume" in result.output
    assert metadata(directory)["execution_status"] == "failed"
    assert metadata(directory)["last_stage"] == "export_reports"
    assert (directory / "analysis.json").exists()
    assert not (directory / "roadmap.json").exists()
    result = invoke("resume", directory)
    assert result.exit_code == 0, result.output
    assert stages(result) == ["export_reports"]
    assert metadata(directory)["execution_status"] == "completed"
    assert {p.name for p in directory.iterdir()} == REPORTS | {"checkpoint.sqlite"}
    assert invoke("resume", directory).exit_code == 1
    analyze.assert_called_once()
    generate.assert_called_once()


@pytest.mark.parametrize(
    "damage", ["version", "scoped", "scoped_stage", "repository", "summary", "source", "database"]
)
def test_resume_rejected(failed, project, models, damage):
    flags = [SUMMARY]
    if damage in {"version", "scoped"}:
        info = metadata(failed)
        info["compatibility"] = VERSION if damage == "scoped" else "unknown"
        (failed / "run.json").write_text(json.dumps(info))
    elif damage == "scoped_stage":
        info = metadata(failed)
        info["last_stage"] = "resolve_scope"
        (failed / "run.json").write_text(json.dumps(info))
    elif damage == "repository":
        (project / "src/main/Hub.kt").write_text("class Changed")
    elif damage == "source":
        flags.append("--allow-source-access")
    elif damage == "summary":
        flags.clear()
    else:
        (failed / "checkpoint.sqlite").write_bytes(b"invalid")
    before = metadata(failed)
    result = invoke("resume", failed, *flags)
    assert result.exit_code == 1 and "Error:" in result.output
    assert not stages(result)
    assert metadata(failed) == before
    for model in models:
        model.assert_called_once()


def test_budget_failure_can_resume_with_larger_limit(failed, models, monkeypatch):
    snapshot = (failed / "snapshot.json").read_bytes()
    analyze, generate = models
    monkeypatch.setenv("CONTEXT_INPUT_BYTES", "256")
    result = invoke("resume", failed, SUMMARY, "--debug")
    assert result.exit_code == 1 and "CONTEXT_INPUT_BYTES" in result.output
    assert "architera resume" in result.output
    assert metadata(failed)["failure_category"] == "context_budget"
    assert KEY not in result.output and "private-literal" not in result.output
    generate.assert_called_once()
    monkeypatch.delenv("CONTEXT_INPUT_BYTES")
    result = invoke("resume", failed, SUMMARY)
    assert result.exit_code == 0, result.output
    assert (failed / "snapshot.json").read_bytes() == snapshot
    analyze.assert_called_once()
    assert generate.call_count == 2
