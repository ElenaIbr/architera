"""Build compact repository context for language model analysis."""

import json
from collections import Counter
from typing import Any

from architera.codebase.policy import AccessPolicy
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


def structural_summary(android: AndroidSnapshot) -> dict[str, Any]:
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
            "examples": [example for _, example in examples[:2]],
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


def build_android_context(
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


def build_repository_context(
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
        context["android"] = build_android_context(snapshot.android)

    return context


def build_context_json(
    snapshot: RepositorySnapshot,
    *,
    allow_structural_summary: bool = False,
) -> str:
    """Serialize repository context into compact JSON for LLM input."""
    context = build_repository_context(snapshot)
    if allow_structural_summary and snapshot.android is not None:
        context["android"]["structural_summary"] = structural_summary(snapshot.android)

    return json.dumps(
        context,
        ensure_ascii=False,
        separators=(",", ":"),
    )
