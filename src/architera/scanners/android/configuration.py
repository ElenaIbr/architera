"""Static analysis of Android and Gradle build configuration."""

import re
import tomllib
from pathlib import Path, PurePosixPath

from architera.models.android.configuration import (
    ConfigurationSnapshot,
    ModuleConfiguration,
)
from architera.models.android.module import AndroidModule
from architera.models.file import FileInventoryEntry
from architera.scanners.android.ui import extract_build_feature


def extract_string(
    content: str,
    property_name: str,
) -> str | None:
    """Extract a string property from a Gradle build script."""
    pattern = (
        rf"\b{re.escape(property_name)}\s*(?:=\s*)?"
        r"""["']([^"']+)["']"""
    )

    match = re.search(pattern, content)

    return match.group(1) if match else None


def extract_integer(
    content: str,
    *property_names: str,
) -> int | None:
    """Extract a numeric Gradle configuration property."""
    for name in property_names:
        pattern = (
            rf"\b{re.escape(name)}\s*(?:=\s*)?"
            r"\(?\s*(\d+)\b"
        )

        match = re.search(pattern, content)

        if match:
            return int(match.group(1))

    return None


def extract_java_version(content: str) -> str | None:
    """Extract an explicitly configured Java compatibility version."""
    match = re.search(
        r"\bsourceCompatibility\s*(?:=\s*)?"
        r"JavaVersion\.VERSION_([\d_]+)",
        content,
    )

    if match:
        return match.group(1).replace("_", ".")

    return None


def extract_jvm_target(content: str) -> str | None:
    """Extract the configured Kotlin JVM target."""
    value = extract_string(content, "jvmTarget")

    if value is not None:
        return value

    match = re.search(
        r"\bJvmTarget\.JVM_([\d_]+)",
        content,
    )

    if match:
        return match.group(1).replace("_", ".")

    return None


def extract_named_entries(
    content: str,
    block_name: str,
) -> list[str]:
    """Extract explicitly named entries from a Gradle configuration block."""
    match = re.search(
        rf"\b{re.escape(block_name)}\s*\{{",
        content,
    )

    if match is None:
        return []

    start = match.end()
    depth = 1
    end = start

    while end < len(content) and depth > 0:
        character = content[end]

        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1

        end += 1

    block = content[start : end - 1]

    entries = set(
        re.findall(
            r"""\b(?:create|register|getByName|named)\s*"""
            r"""\(\s*["']([^"']+)["']\s*\)""",
            block,
        )
    )

    entries.update(
        re.findall(
            r"(?m)^\s*(\w+)\s*\{",
            block,
        )
    )

    return sorted(entries)


def extract_gradle_version(content: str) -> str | None:
    """Extract the Gradle version from a wrapper distribution URL."""
    match = re.search(
        r"gradle-([\w.-]+)-(?:bin|all)\.zip",
        content,
    )

    return match.group(1) if match else None


def extract_plugin_version(
    content: str,
    plugin_id: str,
) -> str | None:
    """Extract an explicitly declared Gradle plugin version."""
    pattern = (
        rf"""\bid\s*\(?\s*["']{re.escape(plugin_id)}["']"""
        r"""\s*\)?\s*version\s*["']([^"']+)["']"""
    )

    match = re.search(pattern, content)

    return match.group(1) if match else None


def analyze_version_catalog(
    content: str,
    snapshot: ConfigurationSnapshot,
) -> None:
    """Extract Android and Kotlin plugin versions from a version catalog."""
    catalog = tomllib.loads(content)

    versions = catalog.get("versions", {})
    plugins = catalog.get("plugins", {})

    if not isinstance(plugins, dict) or not isinstance(versions, dict):
        raise ValueError("Expected tables for plugins and versions.")

    for plugin in plugins.values():
        if not isinstance(plugin, dict):
            continue

        plugin_id = plugin.get("id", "")
        if not isinstance(plugin_id, str):
            raise ValueError("Expected a string plugin identifier.")
        version = plugin.get("version")

        if isinstance(version, dict):
            reference = version.get("ref")
            if reference is not None and not isinstance(reference, str):
                raise ValueError("Expected a string plugin version reference.")
            version = versions.get(reference)

        if not isinstance(version, str):
            continue

        if plugin_id.startswith("com.android.") and snapshot.agp_version is None:
            snapshot.agp_version = version

        elif plugin_id.startswith("org.jetbrains.kotlin.") and snapshot.kotlin_version is None:
            snapshot.kotlin_version = version


def analyze_module_configuration(
    module: AndroidModule,
    content: str,
) -> ModuleConfiguration:
    """Extract build configuration from a Gradle module."""
    configuration = ModuleConfiguration(
        module=module.name,
        namespace=extract_string(content, "namespace"),
        min_sdk=extract_integer(content, "minSdk", "minSdkVersion"),
        target_sdk=extract_integer(content, "targetSdk", "targetSdkVersion"),
        compile_sdk=extract_integer(content, "compileSdk", "compileSdkVersion"),
        java_version=extract_java_version(content),
        jvm_target=extract_jvm_target(content),
        build_types=extract_named_entries(content, "buildTypes"),
        product_flavors=extract_named_entries(content, "productFlavors"),
    )

    for feature in (
        "compose",
        "viewBinding",
        "dataBinding",
        "buildConfig",
        "aidl",
        "resValues",
        "shaders",
    ):
        value = extract_build_feature(content, feature)

        if value is not None:
            configuration.build_features[feature] = value

    if module.build_file is not None:
        configuration.evidence.append(module.build_file)

    return configuration


def scan_configuration(
    root: Path,
    modules: list[AndroidModule],
    inventory: list[FileInventoryEntry],
    warnings: list[str],
) -> ConfigurationSnapshot:
    """Collect project-wide and module-level build configuration."""
    snapshot = ConfigurationSnapshot()

    for file in inventory:
        path = PurePosixPath(file.path)

        if "buildSrc" in path.parts:
            snapshot.uses_build_src = True

        if "build-logic" in path.parts:
            snapshot.uses_convention_plugins = True

        is_wrapper = path.name == "gradle-wrapper.properties"
        is_catalog = path.name.endswith(".versions.toml")

        if not is_wrapper and not is_catalog:
            continue

        try:
            content = (root / file.path).read_text(encoding="utf-8")

            if is_wrapper:
                snapshot.gradle_version = extract_gradle_version(content)

            if is_catalog:
                snapshot.uses_version_catalog = True
                snapshot.version_catalog_files.append(file.path)

                analyze_version_catalog(content, snapshot)

            snapshot.evidence.append(file.path)

        except (OSError, ValueError) as error:
            warnings.append(f"Unable to analyze configuration file {file.path}: {error}")

    for module in modules:
        if module.build_file is None:
            continue

        try:
            content = (root / module.build_file).read_text(encoding="utf-8")

            configuration = analyze_module_configuration(module, content)

            snapshot.modules.append(configuration)
            snapshot.evidence.append(module.build_file)

            if snapshot.agp_version is None:
                for plugin_id in (
                    "com.android.application",
                    "com.android.library",
                ):
                    version = extract_plugin_version(content, plugin_id)

                    if version is not None:
                        snapshot.agp_version = version
                        break

            if snapshot.kotlin_version is None:
                for plugin_id in (
                    "org.jetbrains.kotlin.android",
                    "org.jetbrains.kotlin.jvm",
                    "org.jetbrains.kotlin.multiplatform",
                ):
                    version = extract_plugin_version(content, plugin_id)

                    if version is not None:
                        snapshot.kotlin_version = version
                        break

        except (OSError, UnicodeError) as error:
            warnings.append(f"Unable to analyze build configuration {module.build_file}: {error}")

    snapshot.version_catalog_files = sorted(set(snapshot.version_catalog_files))

    snapshot.evidence = sorted(set(snapshot.evidence))

    return snapshot
