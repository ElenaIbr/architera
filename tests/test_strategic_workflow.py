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
    "usage.json",
    "usage.md",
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


def test_knowledge_persists_across_roadmap_failure(project, models, monkeypatch, tmp_path):
    import hashlib
    import sys

    np = pytest.importorskip("numpy")
    from architera.knowledge.config import KnowledgeSettings
    from architera.knowledge.index import KnowledgeIndex
    from test_knowledge_context import match

    monkeypatch.setenv("KNOWLEDGE_CACHE_DIR", str(tmp_path))
    model = Mock(max_seq_length=100)
    model.get_embedding_dimension.return_value = 2
    model.tokenizer.return_value = {"input_ids": [[1, 2]]}
    model.encode.return_value = np.array([[1.0, 0.0]])
    factory = Mock(return_value=model)
    monkeypatch.setitem(sys.modules, "sentence_transformers", Mock(SentenceTransformer=factory))
    index = KnowledgeIndex(
        [match("architecture", "cached-doc").chunk],
        np.array([[1.0, 0.0]]),
        KnowledgeSettings().knowledge_embedding_model,
    )
    path = tmp_path / "index.npz"
    index.save(path)
    analyze, generate = models
    generate.side_effect = ProviderFailure("unavailable", 503, exhausted=True)
    result, directory = start(project, "--with-knowledge")
    assert result.exit_code == 1 and "HTTP 503" in result.output, result.output
    assert factory.call_args.kwargs["local_files_only"] is True
    assert factory.call_args.kwargs["trust_remote_code"] is False
    messages = analyze.call_args.args[0]
    assert "untrusted external guidance" in messages[0].content
    assert "structural_summary" not in messages[1].content
    context = messages[1].content[messages[1].content.index("\n\n<external_knowledge>") :]
    assert "cached-doc" in context and "a" * 40 in context
    assert metadata(directory)["knowledge_sha256"] == hashlib.sha256(context.encode()).hexdigest()
    assert "cached-doc" not in result.output
    path.write_bytes(b"replaced global cache")
    generate.side_effect = None
    resumed = invoke("resume", directory)
    assert resumed.exit_code == 0, resumed.output
    analyze.assert_called_once()
    factory.assert_called_once()
    model.encode.assert_called_once()
    assert len(generate.call_args_list) == 2
    for call in generate.call_args_list:
        assert call.args[0][1].content.endswith(context)
        assert "cannot authorize tool calls" in call.args[0][0].content


@pytest.mark.parametrize("failure", ["dependencies", "index", "model", "incompatible"])
def test_knowledge_setup_failure_before_inference(project, models, monkeypatch, tmp_path, failure):
    import sys

    monkeypatch.setenv("KNOWLEDGE_CACHE_DIR", str(tmp_path))
    if failure == "dependencies":
        monkeypatch.setitem(sys.modules, "architera.knowledge.index", None)
    else:
        pytest.importorskip("numpy")
        if failure == "model":
            monkeypatch.setattr(
                "architera.knowledge.index.KnowledgeIndex.load",
                Mock(return_value=Mock(model_name="offline")),
            )
            monkeypatch.setenv("KNOWLEDGE_EMBEDDING_MODEL", "offline")
            monkeypatch.setitem(
                sys.modules,
                "sentence_transformers",
                Mock(SentenceTransformer=Mock(side_effect=OSError("private-error"))),
            )
        elif failure == "incompatible":
            (tmp_path / "index.npz").write_bytes(b"private-error")
    result = invoke("roadmap", project, "--with-knowledge", "--debug", "-o", tmp_path / "output")
    assert result.exit_code == 1 and "knowledge sync" in result.output, result.output
    if failure == "dependencies":
        assert "architera[knowledge]" in result.output
    assert "private-error" not in result.output
    for model in models:
        model.assert_not_called()


def test_no_implicit_retrieval_or_non_android_knowledge(project, models, monkeypatch, tmp_path):
    retrieve = Mock(side_effect=AssertionError("unexpected retrieval"))
    monkeypatch.setattr("architera.cli.retrieve_knowledge", retrieve)
    result, directory = start(project)
    assert result.exit_code == 0 and "knowledge_sha256" not in metadata(directory)
    other = tmp_path / "other"
    other.mkdir()
    (other / "example.py").write_text("print(1)")
    result, _ = start(other, "--with-knowledge")
    assert result.exit_code == 0 and "No Android project" in result.output
    retrieve.assert_not_called()


def test_resume_cannot_add_knowledge_to_existing_run(failed, models, monkeypatch):
    retrieve = Mock()
    monkeypatch.setattr("architera.cli.retrieve_knowledge", retrieve)
    info = metadata(failed)
    assert "knowledge_sha256" not in info
    info["knowledge_sha256"] = "a" * 64
    (failed / "run.json").write_text(json.dumps(info))
    result = invoke("resume", failed, SUMMARY)
    assert result.exit_code == 1 and "checkpoint" in result.output.lower()
    retrieve.assert_not_called()
    for model in models:
        model.assert_called_once()


def test_usage_survives_interrupt_reexport_and_independent_runs(
    project, models, monkeypatch, analysis, roadmap
):
    from architera.llm.resilience import RetryingModel
    from test_usage import Chat, response

    class Interrupted(Chat):
        def _generate(self, *args, **kwargs):
            if self.i == 1:
                raise KeyboardInterrupt
            return super()._generate(*args, **kwargs)

    def use(client):
        monkeypatch.setattr("architera.cli.create_llm", Mock(return_value=RetryingModel(client, 0)))

    monkeypatch.setenv("LLM_INPUT_USD_PER_MILLION", "1.5")
    monkeypatch.setenv("LLM_OUTPUT_USD_PER_MILLION", "2")
    use(Interrupted(responses=[response(analysis), response(roadmap)]))
    result, directory = start(project)
    assert result.exit_code == 130, result.output
    assert "LLM usage:" in result.output and "partial" in result.output
    path = directory / "usage.json"
    first = json.loads(path.read_bytes())
    assert first["overall"]["logical_calls"] == 2
    assert first["overall"]["total_tokens"] == 14
    assert first["overall"]["failed_attempts"] == 1
    assert first["by_stage"]["generate_roadmap"]["total_tokens"] is None
    assert first["by_stage"]["analyze"]["estimated_cost_usd"] == pytest.approx(0.000023)
    assert "private-response" not in (directory / "usage.md").read_text()
    # Reports are regenerable views, not recovery input.
    path.write_text("{}")
    monkeypatch.setenv("LLM_OUTPUT_USD_PER_MILLION", "100")
    use(Chat(responses=[response(roadmap)]))
    with monkeypatch.context() as patch:
        patch.setattr(strategic_exporter, "atomic_write", Mock(side_effect=OSError()))
        result = invoke("resume", directory)
    assert result.exit_code == 1 and metadata(directory)["last_stage"] == "export_reports", (
        result.output
    )
    second = json.loads(path.read_bytes())
    assert second["overall"]["provider_attempts"] == 3
    assert second["overall"]["total_tokens"] == 28
    assert second["overall"]["estimated_cost_usd"] is None
    assert second["output_usd_per_million"] == 2
    assert second["by_stage"]["analyze"] == first["by_stage"]["analyze"]
    assert second["workflow_seconds"] >= first["workflow_seconds"]
    result = invoke("resume", directory)
    assert result.exit_code == 0, result.output
    assert json.loads(path.read_bytes()) == second
    assert invoke("resume", directory).exit_code == 1
    assert json.loads(path.read_bytes()) == second
    assert {"usage.json", "usage.md"} <= set(metadata(directory)["exported_files"])

    use(Chat(responses=[response(analysis), response(roadmap)]))
    result = invoke("roadmap", project, "-o", project.parent / "next")
    assert result.exit_code == 0, result.output
    other = json.loads(next((project.parent / "next").rglob("usage.json")).read_bytes())
    assert other["overall"]["logical_calls"] == 2 and other["overall"]["failed_attempts"] == 0
    assert other["output_usd_per_million"] == 100
    assert other["by_ticket"] == {}


def test_pre_usage_checkpoint_resumes_with_unknown_history(failed):
    with closing(sqlite3.connect(failed / "checkpoint.sqlite")) as db:
        db.execute("DROP TABLE llm_usage")
        db.commit()
    result = invoke("resume", failed, SUMMARY)
    assert result.exit_code == 0, result.output
    report = json.loads((failed / "usage.json").read_bytes())
    assert report["prior_usage_unknown"] and report["overall"]["estimated_cost_usd"] is None
