"""Offline context sizing and preservation checks using synthetic Android data."""

import json
from datetime import UTC, datetime

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from architera.analysis.analyzer import ArchitectureAnalyzer
from architera.context.budget import (
    ContextBudget,
    ContextBudgetError,
    compact_json,
    fit_messages,
    measure,
    size,
)
from architera.context.builder import (
    StageContext,
    _metadata,
    build_context_json,
    build_repository_context,
)
from architera.models.analysis.architecture import ArchitectureAnalysis
from architera.models.android.snapshot import AndroidSnapshot
from architera.models.file import FileInventoryEntry
from architera.models.planning.request import ModernizationRequest
from architera.models.snapshot import RepositorySnapshot
from architera.models.technology import DetectedTechnology
from architera.planning.discovery import CandidateDiscovery
from architera.planning.planner import ScopedPlanner
from test_plan_validator import make_change, make_component, make_plan, make_scope


def synthetic(count=3840, modules=18):
    files = []
    data = {
        "modules": [],
        "ui": {"modules": []},
        "testing": {"modules": []},
        "architecture": {"modules": []},
        "configuration": {"modules": [], "gradle_version": "8.8"},
        "dependencies": {"module_dependencies": [], "external_dependencies": []},
    }
    for index in range(modules):
        path = f"feature{index:02}"
        name = f":{path}"
        paths = [
            f"{path}/src/main/kotlin/example/screen/Screen{i:04}.kt"
            for i in range(index, count, modules)
        ]
        files.extend(
            FileInventoryEntry(path=p, extension=".kt", size_bytes=120, content_hash="secret-hash")
            for p in paths
        )
        build = f"{path}/build.gradle.kts"
        data["modules"].append(
            dict(name=name, path=path, build_file=build, kotlin_file_count=len(paths))
        )
        data["ui"]["modules"].append(dict(module=name, compose_files=paths[:100]))
        data["testing"]["modules"].append(dict(module=name, unit_test_files=paths[100:120]))
        data["architecture"]["modules"].append(
            dict(module=name, view_model_files=paths[120:], detected_layers=["presentation"])
        )
        data["configuration"]["modules"].append(dict(module=name, compile_sdk=35))
        if index:
            data["dependencies"]["module_dependencies"].append(
                dict(
                    source_module=name,
                    target_module=":feature00",
                    configuration="api",
                    source_file=build,
                )
            )
        data["dependencies"]["external_dependencies"].append(
            dict(
                module=name,
                configuration="implementation",
                group="example",
                artifact="core",
                version="1.2.3",
                source_file=build,
            )
        )
    return RepositorySnapshot(
        repository_name="sample",
        scanned_at=datetime.now(UTC),
        files=files,
        technologies=[
            DetectedTechnology(
                name="Android",
                category="platform",
                evidence=[m["build_file"] for m in data["modules"]],
            )
        ],
        android=AndroidSnapshot.model_validate(data),
    )


def test_large_context_preserves_counts_and_relationships(caplog):
    snapshot = synthetic()
    before = snapshot.model_dump_json()
    raw = size(compact_json(_metadata(snapshot)))
    caplog.set_level("DEBUG", logger="architera.workflow.progress")
    encoded = build_context_json(snapshot)
    print(f"3840 files, 18 modules: {raw} -> {size(encoded)} bytes")
    assert size(encoded) < raw // 4
    assert size(encoded) <= ContextBudget().repository_bytes
    assert encoded == build_context_json(snapshot)
    result = json.loads(encoded)
    assert result["file_count"] == 3840
    assert result["technologies"][0]["evidence"]["count"] == 18
    android = result["android"]
    assert len(android["modules"]) == 18
    assert android["configuration"]["gradle_version"] == "8.8"
    assert all(m["compile_sdk"] == 35 for m in android["configuration"]["modules"])
    total = 0
    for category, key in [
        ("architecture", "view_model_files"),
        ("ui", "compose_files"),
        ("testing", "unit_test_files"),
    ]:
        for row in android[category]:
            sample = row[key]
            assert len(sample["examples"]) == 3
            total += sample["count"]
    assert total == 3840
    for key, table in android["dependencies"].items():
        records = [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]
        assert records == [
            dep.model_dump(exclude_none=True) for dep in getattr(snapshot.android.dependencies, key)
        ]
    assert snapshot.model_dump_json() == before
    assert "secret-hash" not in encoded
    for label in (
        "stage=analyze.repository",
        "original_bytes=",
        "compacted_bytes=",
        "budget_bytes=",
        "level=",
        "omitted=",
    ):
        assert label in caplog.text
    assert "Screen" not in caplog.text and "feature00" not in caplog.text


def test_small_and_reordered_samples():
    snapshot = synthetic(2, 1)
    view = build_repository_context(snapshot)
    sample = view["android"]["ui"][0]["compose_files"]
    assert sample == {"count": 2, "examples": [f.path for f in snapshot.files]}
    snapshot.android.ui.modules[0].compose_files.reverse()
    assert build_repository_context(snapshot) == view


def test_stage_views_keep_exact_candidates_and_scoped_paths(llm, structured_llm, analysis, roadmap):
    snapshot = synthetic()
    target = snapshot.files[-1].path
    assert target not in build_context_json(snapshot)
    candidates = CandidateDiscovery().discover(
        snapshot=snapshot, focus="Screen3833", max_candidates=100
    )
    assert target in {c.path for c in candidates}
    scope = make_scope(
        primary_scope=[make_component(target)],
        supporting_scope=[],
        investigation_files=[snapshot.files[0].path],
    )
    plan = make_plan(changes=[make_change(initiative_ids=[], target_components=[target])])
    structured_llm.invoke.return_value = plan
    planner = ScopedPlanner(llm=llm)
    planner.generate(
        snapshot=snapshot,
        request=ModernizationRequest(goal="Preserve café"),
        scope=scope,
        analysis=analysis,
        roadmap=roadmap,
    )
    human = structured_llm.invoke.call_args.args[0][-1].content
    assert target in human and scope.model_dump_json() in human and "Preserve café" in human
    assert "area_assessments" not in human and "completion_criteria" not in human
    android = json.loads(human.split("<repository_context>")[1].split("</repository_context>")[0])[
        "android"
    ]
    assert {row["module"] for row in android["architecture"]} == {":feature00", ":feature17"}
    for stage in ("resolve_scope", "generate_roadmap", "decompose_tickets"):
        view = build_repository_context(
            snapshot, stage=stage, paths=(target,), allow_structural_summary=True
        )
        assert "ui" not in view["android"] and "structural_summary" not in view["android"]
        assert ("architecture" in view["android"]) == (stage == "resolve_scope")
        assert view["android"]["dependencies"] == android["dependencies"]
        if stage == "decompose_tickets":
            assert len(view["android"]["configuration"]["modules"]) == 1


def test_tighter_repository_ceiling_preserves_counts():
    snapshot = synthetic()
    limit = size(build_context_json(snapshot, budget=ContextBudget(examples=0)))
    result = build_context_json(snapshot, budget=ContextBudget(repository_bytes=limit))
    assert size(result) <= limit
    assert json.loads(result)["android"]["ui"][0]["compose_files"] == {"count": 100, "examples": []}
    with pytest.raises(ContextBudgetError, match="repository"):
        build_context_json(snapshot, budget=ContextBudget(repository_bytes=100))


def test_authorized_summary_can_be_omitted_without_losing_module_counts():
    snapshot = synthetic()
    before = snapshot.model_dump_json()
    base = build_context_json(snapshot, budget=ContextBudget(examples=0))
    assert "structural_summary" not in json.loads(base)["android"]
    authorized = build_repository_context(snapshot, allow_structural_summary=True)
    assert "structural_summary" in authorized["android"]
    budget = ContextBudget(repository_bytes=size(base) + 100)
    reduced = build_repository_context(snapshot, allow_structural_summary=True, budget=budget)
    assert reduced["structural_summary_omitted"] is True
    assert reduced["android"] == json.loads(base)["android"]
    assert size(compact_json(reduced)) <= budget.repository_bytes
    assert snapshot.model_dump_json() == before


def test_complete_input_includes_schema_feedback_and_utf8():
    schema = ArchitectureAnalysis.model_json_schema()
    messages = [SystemMessage(content="system"), HumanMessage(content="évidence" + "feedback")]
    limit = measure(messages, schema)
    assert limit > measure(messages, {})

    def assemble(cap):
        return fit_messages(
            "analyze",
            "system",
            [("évidence", 0)],
            "feedback",
            ArchitectureAnalysis,
            ContextBudget(input_bytes=cap),
        )

    assert assemble(limit) == messages
    with pytest.raises(ContextBudgetError, match="analyze"):
        assemble(limit - 1)


def test_compacts_advice_before_mandatory_context():
    mandatory = "keep exact evidence" * 200
    context = StageContext({"file_count": 100}, [mandatory], ["optional" * 80])
    schema = ArchitectureAnalysis.model_json_schema()
    full = next(context.variants(ContextBudget()))[0]
    limit = measure([SystemMessage(content="sys"), HumanMessage(content=full)], schema) - 1
    budget = ContextBudget(planning_bytes=limit)
    assert "optional" in next(context.variants(budget))[0]
    messages = fit_messages(
        "generate_plan", "sys", context.variants(budget), "", ArchitectureAnalysis, budget
    )
    assert measure(messages, schema) <= limit
    assert mandatory in messages[1].content
    assert "keep exact evidence" in messages[1].content
    assert "omitted" in messages[1].content
    assert "optional" not in messages[1].content


def test_correction_is_budgeted_before_retry(llm, structured_llm, analysis, monkeypatch):
    snapshot = synthetic(4, 1)
    structured_llm.invoke.return_value = analysis
    ArchitectureAnalyzer(llm).analyze(snapshot)
    limit = measure(
        structured_llm.invoke.call_args.args[0], ArchitectureAnalysis.model_json_schema()
    )
    monkeypatch.setenv("CONTEXT_INPUT_BYTES", str(limit))
    structured_llm.invoke.reset_mock()
    structured_llm.invoke.return_value = analysis.model_copy(update={"area_assessments": []})
    with pytest.raises(ContextBudgetError):
        ArchitectureAnalyzer(llm).analyze(snapshot)
    structured_llm.invoke.assert_called_once()


def test_config_precedence_and_invalid_limits(tmp_path, monkeypatch):
    from architera.llm.factory import LLMConfigurationError, load_settings

    config = tmp_path / "test.env"
    config.write_text("CONTEXT_EXAMPLES=1\nCONTEXT_REPOSITORY_BYTES=4096\n")
    monkeypatch.setitem(ContextBudget.model_config, "env_file", config)
    monkeypatch.setenv("CONTEXT_EXAMPLES", "2")
    assert ContextBudget().examples == 2 and ContextBudget().repository_bytes == 4096
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "offline")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-secret")
    monkeypatch.setenv("CONTEXT_PLANNING_BYTES", "0")
    with pytest.raises(LLMConfigurationError, match="CONTEXT_PLANNING_BYTES") as error:
        load_settings()
    assert "synthetic-secret" not in str(error.value)
