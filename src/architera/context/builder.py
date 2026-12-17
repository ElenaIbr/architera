"""Build compact repository context for language model analysis."""

import json
import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from architera.codebase.policy import AccessPolicy
from architera.context.budget import (
    ContextBudget,
    ContextBudgetError,
    compact_json,
    logger,
    report,
    size,
)
from architera.models.android.snapshot import AndroidSnapshot
from architera.models.snapshot import RepositorySnapshot

# Only established metadata belongs in ordinary planning requests.
ARCHITECTURE_METADATA = {
    "module",
    "view_model_files",
    "repository_files",
    "use_case_files",
    "data_source_files",
    "domain_model_files",
    "mapper_files",
    "dependency_injection_files",
    "dependency_injection_frameworks",
    "network_files",
    "database_files",
    "detected_layers",
}
SUMMARY_BYTES = 12_000
SUMMARY_MODULES = 12


def _priority(tags: list[str]) -> tuple[int, int]:
    """Prefer possible coupling over common individual framework mentions."""
    concerns = {
        "cross_module",
        "cross_layer_hint",
        "mixed_responsibilities",
        "possible_test_barrier",
    }
    return len(concerns.intersection(tags)), len(tags)


def structural_summary(android: AndroidSnapshot, limit: int = 2) -> dict[str, Any]:
    """Bound explicitly authorized evidence. Never serialize facts or symbol names."""
    modules = android.architecture.modules
    result: dict[str, Any] = {"module_count": len(modules), "modules": [], "truncated": False}
    policy = AccessPolicy()
    for module in modules[:SUMMARY_MODULES]:
        # Pick one owner per file so unrelated classes never look like one component.
        examples = []
        for source in module.sources:
            if (
                not source.indicators
                or len(source.path) > 240
                or not policy.permits_path(source.path)
            ):
                continue
            owner = max(source.indicators, key=lambda key: _priority(source.indicators[key]))
            tags = source.indicators[owner]
            lines = {
                edge.line for edge in source.dependencies if edge.owner == owner and edge.indicators
            }
            if not lines:
                lines = {
                    f.line
                    for f in source.facts
                    if f.name == owner and f.kind in {"object", "global"}
                }
            examples.append(
                (
                    _priority(tags),
                    {
                        "path": source.path,
                        "status": source.status,
                        "indicator_lines": sorted(lines)[:4],
                        "possible_indicators": tags[:16],
                    },
                )
            )
        examples.sort(key=lambda pair: pair[0], reverse=True)
        item = {
            "module": module.module[:120],
            "coverage": module.coverage,
            "component_indicators": module.indicator_counts,
            "framework_import_files": module.framework_import_files,
            "declarations": dict(
                Counter(
                    fact.kind
                    for source in module.sources
                    for fact in source.facts
                    if fact.kind in {"class", "interface", "record", "enum", "object", "companion"}
                )
            ),
            "layer_hint_files": dict(
                Counter(hint for source in module.sources for hint in source.layer_hints)
            ),
            "examples": [example for _, example in examples[: min(limit, 2)]],
            "reference_matches": dict(
                Counter(edge.match for source in module.sources for edge in source.dependencies)
            ),
        }
        result["modules"].append(item)
        if len(json.dumps(result).encode()) > SUMMARY_BYTES:
            result["modules"].pop()
            break
    result["truncated"] = len(result["modules"]) < len(modules)
    return result


def _android_metadata(
    android: AndroidSnapshot,
) -> dict[str, Any]:
    """Build architecture-oriented context from Android scan results."""
    modules = [
        module.model_dump(
            exclude={"evidence"},
            exclude_none=True,
        )
        for module in android.modules
    ]

    dependencies = android.dependencies.model_dump(exclude_none=True)

    ui = [
        module.model_dump(
            exclude={"evidence"},
            exclude_none=True,
        )
        for module in android.ui.modules
    ]

    architecture = [
        module.model_dump(include=ARCHITECTURE_METADATA, exclude_none=True)
        for module in android.architecture.modules
        if module.module != "<unassigned>"
    ]

    testing = [
        module.model_dump(
            exclude={"evidence"},
            exclude_none=True,
        )
        for module in android.testing.modules
    ]

    configuration = android.configuration.model_dump(
        exclude={
            "evidence": True,
            "modules": {
                "__all__": {"evidence"},
            },
        },
        exclude_none=True,
    )

    return {
        "modules": modules,
        "dependencies": dependencies,
        "ui": ui,
        "architecture": architecture,
        "testing": testing,
        "configuration": configuration,
        "warnings": [
            w for w in android.warnings if not w.startswith("Structural analysis incomplete")
        ],
    }


def _metadata(
    snapshot: RepositorySnapshot,
) -> dict[str, Any]:
    """Convert a repository snapshot into architecture analysis context."""
    context: dict[str, Any] = {
        "repository_name": snapshot.repository_name,
        "schema_version": snapshot.schema_version,
        "file_count": len(snapshot.files),
        "languages": [language.model_dump() for language in snapshot.languages],
        "technologies": [technology.model_dump() for technology in snapshot.technologies],
        "warnings": snapshot.warnings,
    }

    if snapshot.git is not None:
        context["git"] = snapshot.git.model_dump(exclude_none=True)

    if snapshot.android is not None:
        context["android"] = _android_metadata(snapshot.android)

    return context


def _sample(paths: list[str], limit: int) -> dict:
    """Spread samples over sorted paths so a single directory need not dominate."""
    ordered = sorted(paths) if limit else paths
    count = len(ordered)
    take = min(limit, count)
    return {
        "count": count,
        "examples": [ordered[i * count // take] for i in range(take)],
    }


def _project(context: dict, stage: str, paths: tuple[str, ...], limit: int) -> int:
    """Operate only on detached metadata. Keep build and dependency records intact."""
    omitted = 0

    def summarize(items, examples):
        nonlocal omitted
        sample = _sample(items, examples)
        omitted += sample["count"] - len(sample["examples"])
        return sample

    for technology in context.get("technologies", []):
        technology["evidence"] = summarize(technology["evidence"], limit)
    if "warnings" in context:
        context["warnings"] = summarize(context["warnings"], limit)
    android = context.get("android")
    if android is None:
        return omitted
    android["warnings"] = summarize(android["warnings"], limit)
    config = android["configuration"]
    config["version_catalog_files"] = summarize(config["version_catalog_files"], limit)
    # Scope discovery needs module boundaries, while later stages already have exact paths.
    relevant = {
        module["name"]
        for module in android["modules"]
        if module["path"] in {".", ""}
        or any(
            path == module["path"]
            or path.startswith(module["path"] + "/")
            or module["path"].startswith(path + "/")
            for path in paths
        )
    }
    if stage == "decompose_tickets" and relevant:
        # Keep the module graph and coordinates, but restrict detailed build flags.
        module_configs = config["modules"]
        config["modules"] = [row for row in module_configs if row["module"] in relevant]
        omitted += len(module_configs) - len(config["modules"])

    for category in ("architecture", "testing", "ui"):
        rows = android[category]
        if stage in {"decompose_tickets", "generate_roadmap"} or (
            stage == "resolve_scope" and category != "architecture"
        ):
            omitted += len(rows)
            del android[category]
            continue
        if stage == "generate_plan" and relevant:
            selected = [row for row in rows if row["module"] in relevant]
            omitted += len(rows) - len(selected)
            android[category] = selected
        for row in android[category]:
            for key, items in list(row.items()):
                if key.endswith("_files"):
                    row[key] = summarize(items, limit)

    # Repeated Gradle field names need only be sent once per collection.
    for key, records in android["dependencies"].items():
        if len(records) > 4:
            columns = sorted({key for record in records for key in record})
            android["dependencies"][key] = {
                "columns": columns,
                "rows": [[record.get(column) for column in columns] for record in records],
            }
    return omitted


def lean_repository(context: dict) -> tuple[dict, int]:
    """Drop samples, retaining exact counts. Keep a marker for optional structural data."""
    removed = 0

    def lean(value):
        nonlocal removed
        if isinstance(value, list):
            return [lean(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key == "examples" and isinstance(item, list):
                removed += len(item)
                result[key] = []
            else:
                result[key] = lean(item)
        return result

    result = lean(context)
    result["omitted"] = result.get("omitted", 0) + removed
    return result, removed


def build_repository_context(
    snapshot: RepositorySnapshot,
    *,
    stage: str = "analyze",
    paths: tuple[str, ...] = (),
    allow_structural_summary: bool = False,
    budget: ContextBudget | None = None,
) -> dict[str, Any]:
    """Select a bounded view without editing scan results or authorized scope."""
    budget = budget or ContextBudget()
    context = _metadata(snapshot)
    if stage == "analyze" and allow_structural_summary and snapshot.android is not None:
        context["android"]["structural_summary"] = structural_summary(
            snapshot.android, budget.examples
        )
    return _bounded(context, stage, paths, budget)


def _bounded(context: dict, stage: str, paths: tuple[str, ...], budget: ContextBudget) -> dict:
    # Serializing the unabridged metadata is only useful for debug measurements.
    original = size(compact_json(context)) if logger.isEnabledFor(logging.DEBUG) else 0
    examples = budget.examples if stage in {"analyze", "generate_plan"} else 0
    context["omitted"] = _project(context, stage, paths, examples)
    limit = budget.repository_bytes
    total = size(compact_json(context))
    level = 1
    if total > limit:
        context, _ = lean_repository(context)
        total = size(compact_json(context))
        level = 2
    if total > limit and "structural_summary" in context.get("android", {}):
        del context["android"]["structural_summary"]
        context["omitted"] += 1
        context["structural_summary_omitted"] = True
        total = size(compact_json(context))
        level = 3
    report(stage + ".repository", original, total, limit, level, context["omitted"])
    if total > limit:
        raise ContextBudgetError(f"Mandatory repository metadata exceeds the {limit}-byte budget.")
    return context


def build_android_context(android: AndroidSnapshot) -> dict[str, Any]:
    """Build the same bounded Android view used in repository analysis."""
    return _bounded({"android": _android_metadata(android)}, "analyze", (), ContextBudget())[
        "android"
    ]


def build_context_json(
    snapshot: RepositorySnapshot,
    *,
    allow_structural_summary: bool = False,
    budget: ContextBudget | None = None,
    stage: str = "analyze",
) -> str:
    return compact_json(
        build_repository_context(
            snapshot, stage=stage, allow_structural_summary=allow_structural_summary, budget=budget
        )
    )


def section(name: str, payload: str) -> str:
    return f"<{name}>\n{payload}\n</{name}>"


def advisory_sections(analysis, roadmap) -> list[str]:
    """Use only strategic summaries and an index of possible roadmap links."""
    sections = []
    if analysis is not None:
        sections.append(
            section("architecture_analysis", analysis.model_dump_json(include={"summary"}))
        )
    if roadmap is not None:
        index = {
            "phases": {"__all__": {"initiatives": {"__all__": {"id", "title", "dependencies"}}}},
            "summary": True,
        }
        sections.append(section("modernization_roadmap", roadmap.model_dump_json(include=index)))
    return sections


@dataclass
class StageContext:
    """Keep optional sections separate from untrusted, mandatory request text."""

    repository: dict
    required: list[str]
    advisory: list[str] = field(default_factory=list)

    def variants(self, budget: ContextBudget):
        repository = self.repository

        def render(extra):
            return "\n\n".join(
                [section("repository_context", compact_json(repository)), *self.required, *extra]
            )

        if (
            self.advisory
            and size("\n\n".join(self.advisory))
            <= min(budget.planning_bytes, budget.input_bytes) // 8
        ):
            yield render(self.advisory), 0
        marker = ['<advisory_context omitted="true"/>'] if self.advisory else []
        omitted = len(self.advisory)
        yield render(marker), omitted
        repository, removed = lean_repository(repository)
        if removed:
            omitted += removed
            yield render(marker), omitted
        if "structural_summary" in repository.get("android", {}):
            del repository["android"]["structural_summary"]
            repository["structural_summary_omitted"] = True
            yield render(marker), omitted + 1
