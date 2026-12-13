"""Static analysis of Android and Gradle project dependencies."""

import re
from pathlib import Path

from architera.models.android.dependency import (
    DependencySnapshot,
    ExternalDependency,
    ModuleDependency,
)
from architera.models.android.module import AndroidModule

# Preserve quoted literals (including URLs) while removing Gradle comments.
_COMMENT_OR_STRING = re.compile(
    r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|//[^\n]*|/\*.*?(?:\*/|\Z)""",
    re.DOTALL,
)
_CONFIGURATION = re.compile(
    r"(?i)(?:\w*(?:implementation|api|compileOnly|runtimeOnly|annotationProcessor|"
    r"compile|runtime|classpath|kapt|ksp)|(?:kapt|ksp)\w+|platform|enforcedPlatform|"
    r"lintChecks|lintPublish|coreLibraryDesugaring)"
)


def _without_comments(content: str) -> str:
    return _COMMENT_OR_STRING.sub(lambda match: match[1] or " ", content)


MODULE_DEPENDENCY_PATTERN = re.compile(
    r"""(?P<configuration>\w+)\s*\(?\s*project\s*\(
    \s*(?:path\s*[:=]\s*)?
    ["'](?P<target>:[^"']+)["']\s*\)""",
    re.VERBOSE,
)

EXTERNAL_DEPENDENCY_PATTERN = re.compile(
    r"""(?P<configuration>\w+)\s*\(?\s*
    ["'](?P<group>[\w.-]+):(?P<artifact>[\w.-]+)
    (?::(?P<version>[^"']+))?["']""",
    re.VERBOSE,
)

CATALOG_DEPENDENCY_PATTERN = re.compile(
    r"""(?P<configuration>\w+)\s*\(?\s*
    (?P<alias>libs\.[\w.]+)""",
    re.VERBOSE,
)


def extract_module_dependencies(
    module: AndroidModule,
    content: str,
) -> list[ModuleDependency]:
    """Extract explicitly declared local project dependencies."""
    if module.build_file is None:
        return []

    return [
        ModuleDependency(
            source_module=module.name,
            target_module=match.group("target"),
            configuration=match.group("configuration"),
            source_file=module.build_file,
        )
        for match in MODULE_DEPENDENCY_PATTERN.finditer(_without_comments(content))
        if _CONFIGURATION.fullmatch(match["configuration"])
    ]


def extract_external_dependencies(
    module: AndroidModule,
    content: str,
) -> list[ExternalDependency]:
    """Extract external coordinates and version catalog references."""
    if module.build_file is None:
        return []

    dependencies: list[ExternalDependency] = []

    content = _without_comments(content)
    for match in EXTERNAL_DEPENDENCY_PATTERN.finditer(content):
        if not _CONFIGURATION.fullmatch(match["configuration"]):
            continue
        dependencies.append(
            ExternalDependency(
                module=module.name,
                configuration=match.group("configuration"),
                group=match.group("group"),
                artifact=match.group("artifact"),
                version=match.group("version"),
                source_file=module.build_file,
            )
        )

    for match in CATALOG_DEPENDENCY_PATTERN.finditer(content):
        configuration = match.group("configuration")
        alias = match.group("alias")

        if not _CONFIGURATION.fullmatch(configuration) or alias.startswith("libs.plugins."):
            continue

        dependencies.append(
            ExternalDependency(
                module=module.name,
                configuration=configuration,
                catalog_alias=alias,
                source_file=module.build_file,
            )
        )

    return dependencies


def scan_dependencies(
    root: Path,
    modules: list[AndroidModule],
    warnings: list[str],
) -> DependencySnapshot:
    """Collect declared dependencies across discovered Gradle modules."""
    snapshot = DependencySnapshot()

    for module in modules:
        if module.build_file is None:
            continue

        try:
            content = (root / module.build_file).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            warnings.append(f"Unable to read build file {module.build_file}: {error}")
            continue

        snapshot.module_dependencies.extend(extract_module_dependencies(module, content))

        snapshot.external_dependencies.extend(extract_external_dependencies(module, content))

    return snapshot
