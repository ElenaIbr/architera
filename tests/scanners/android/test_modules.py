"""Tests for Android and Gradle module discovery."""

from pathlib import Path

from architera.scanners.android.modules import (
    belongs_to_module,
    detect_module_type,
    extract_plugins,
    resolve_module_name,
    scan_modules,
)
from architera.scanners.common.files import scan_files


def test_extract_plugins() -> None:
    """Extract plugins declared using Kotlin DSL."""
    content = """
    plugins {
        id("com.android.application")
        id("org.jetbrains.kotlin.android")
    }
    """

    assert extract_plugins(content) == [
        "com.android.application",
        "org.jetbrains.kotlin.android",
    ]


def test_extract_groovy_plugins() -> None:
    """Extract plugins declared using Groovy DSL."""
    content = """
    apply plugin: 'com.android.library'
    apply plugin: 'kotlin-android'
    """

    assert extract_plugins(content) == [
        "com.android.library",
        "kotlin-android",
    ]


def test_detect_module_type() -> None:
    """Identify known Gradle module types."""
    assert detect_module_type(["com.android.application"]) == "android_application"

    assert detect_module_type(["com.android.library"]) == "android_library"

    assert detect_module_type(["org.jetbrains.kotlin.multiplatform"]) == "kotlin_multiplatform"


def test_unknown_module_type() -> None:
    """Keep unknown module types unresolved."""
    assert detect_module_type([]) is None
    assert detect_module_type(["unknown.plugin"]) is None


def test_resolve_module_name() -> None:
    """Convert directory paths to Gradle module names."""
    assert resolve_module_name(".") == ":"
    assert resolve_module_name("app") == ":app"
    assert resolve_module_name("core/network") == ":core:network"


def test_nested_module_ownership() -> None:
    """Assign files only to their nearest enclosing module."""
    module_paths = {".", "core", "core/network"}

    file_path = "core/network/src/main/kotlin/NetworkClient.kt"

    assert belongs_to_module(file_path, "core/network", module_paths)

    assert not belongs_to_module(file_path, "core", module_paths)

    assert not belongs_to_module(file_path, ".", module_paths)


def test_scan_modules(tmp_path: Path) -> None:
    """Discover modules and collect source code metrics."""
    (tmp_path / "build.gradle.kts").write_text(
        "",
        encoding="utf-8",
    )

    app = tmp_path / "app"
    app.mkdir()

    (app / "build.gradle.kts").write_text(
        'plugins { id("com.android.application") }',
        encoding="utf-8",
    )

    source_dir = app / "src/main/kotlin"
    source_dir.mkdir(parents=True)

    (source_dir / "MainActivity.kt").write_text(
        "class MainActivity\n",
        encoding="utf-8",
    )

    (source_dir / "LegacyHelper.java").write_text(
        "class LegacyHelper {}\n",
        encoding="utf-8",
    )

    (app / "src/main/AndroidManifest.xml").write_text(
        "<manifest />",
        encoding="utf-8",
    )

    warnings: list[str] = []
    inventory = scan_files(tmp_path, warnings)

    modules = scan_modules(tmp_path, inventory, warnings)

    modules_by_name = {module.name: module for module in modules}

    assert set(modules_by_name) == {":", ":app"}

    app_module = modules_by_name[":app"]

    assert app_module.module_type == "android_application"
    assert app_module.kotlin_file_count == 1
    assert app_module.java_file_count == 1
    assert app_module.kotlin_line_count == 1
    assert app_module.java_line_count == 1

    assert app_module.manifest_file == "app/src/main/AndroidManifest.xml"

    assert modules_by_name[":"].kotlin_file_count == 0
    assert modules_by_name[":"].java_file_count == 0

    assert warnings == []
