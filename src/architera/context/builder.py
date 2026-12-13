"""Build compact repository context for language model analysis."""

import json
from typing import Any

from architera.models.android.snapshot import AndroidSnapshot
from architera.models.snapshot import RepositorySnapshot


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
        module.model_dump(
            exclude={"evidence"},
            exclude_none=True,
        )
        for module in android.architecture.modules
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
        "warnings": android.warnings,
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
) -> str:
    """Serialize repository context into compact JSON for LLM input."""
    context = build_repository_context(snapshot)

    return json.dumps(
        context,
        ensure_ascii=False,
        separators=(",", ":"),
    )
