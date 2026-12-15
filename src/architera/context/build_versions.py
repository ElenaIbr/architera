"""Narrow consistency checks for explicit current Android build versions."""

import json
import re
from collections.abc import Iterable

from architera.models.snapshot import RepositorySnapshot

_VERSION = re.compile(
    r"\b(?P<tool>Android Gradle Plugin|AGP|Gradle(?: wrapper)?)"
    r"(?:\s*\(AGP\))?(?:\s+version)?(?:\s+(?:is|at|version|of))*"
    r"\s*[:=]?\s*v?(?P<version>\d+(?:\.\d+)+)\b",
    re.I,
)


def build_versions(snapshot: RepositorySnapshot) -> dict[str, str]:
    if not snapshot.android:
        return {}
    config = snapshot.android.configuration
    # Legacy builds often declare AGP only on the buildscript classpath.
    plugins = {
        dep.version
        for dep in snapshot.android.dependencies.external_dependencies
        if dep.configuration == "classpath"
        and dep.group == "com.android.tools.build"
        and dep.artifact == "gradle"
        and dep.version
    }
    if config.agp_version:
        plugins.add(config.agp_version)
    facts = {
        "gradle_version": config.gradle_version,
        "agp_version": next(iter(plugins)) if len(plugins) == 1 else None,
    }
    return {
        key: value
        for key, value in facts.items()
        if value and re.fullmatch(r"\d+(?:\.\d+)+", value)
    }


def version_context(versions: dict[str, str] | None) -> str:
    if not versions:
        return ""
    return f"\n<android_build_versions>{json.dumps(versions)}</android_build_versions>\n"


def version_errors(versions: dict[str, str] | None, observations: Iterable[str]) -> list[str]:
    """Catch swapped versions in current-state observations, never proposed targets."""
    if (
        not versions
        or versions.keys() != {"gradle_version", "agp_version"}
        or len(set(versions.values())) != 2
    ):
        return []
    errors = set()
    for text in observations:
        for match in _VERSION.finditer(text.replace("`", "")):
            gradle = match["tool"].lower().startswith("gradle")
            expected = versions["gradle_version" if gradle else "agp_version"]
            other = versions["agp_version" if gradle else "gradle_version"]
            if match["version"] == other:
                tool = "Gradle wrapper" if gradle else "Android Gradle Plugin"
                errors.add(f"Snapshot reports {tool} {expected}. Distinguish wrapper and plugin.")
    return sorted(errors)
