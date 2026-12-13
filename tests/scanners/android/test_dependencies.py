"""Tests for Android and Gradle dependency analysis."""

from pathlib import Path

from architera.models.android.module import AndroidModule
from architera.scanners.android.dependencies import (
    extract_external_dependencies,
    extract_module_dependencies,
    scan_dependencies,
)


def test_extract_module_dependencies() -> None:
    """Extract local Gradle project dependencies."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    content = """
    dependencies {
        implementation(project(":core:network"))
        api(project(":core:domain"))
    }
    """

    dependencies = extract_module_dependencies(module, content)

    assert len(dependencies) == 2

    assert dependencies[0].source_module == ":app"
    assert dependencies[0].target_module == ":core:network"
    assert dependencies[0].configuration == "implementation"

    assert dependencies[1].target_module == ":core:domain"
    assert dependencies[1].configuration == "api"


def test_extract_groovy_module_dependencies() -> None:
    """Extract project dependencies declared using Groovy DSL."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle",
    )

    content = """
    dependencies {
        implementation project(':core:network')
        api project(path: ':core:domain')
    }
    """

    dependencies = extract_module_dependencies(module, content)

    assert len(dependencies) == 2
    assert dependencies[0].target_module == ":core:network"
    assert dependencies[1].target_module == ":core:domain"


def test_extract_external_dependencies() -> None:
    """Extract external library coordinates and versions."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    content = """
    dependencies {
        implementation("com.squareup.retrofit2:retrofit:2.9.0")
        testImplementation("junit:junit:4.13.2")
    }
    """

    dependencies = extract_external_dependencies(module, content)

    assert len(dependencies) == 2

    retrofit = dependencies[0]

    assert retrofit.module == ":app"
    assert retrofit.configuration == "implementation"
    assert retrofit.group == "com.squareup.retrofit2"
    assert retrofit.artifact == "retrofit"
    assert retrofit.version == "2.9.0"
    assert retrofit.catalog_alias is None

    junit = dependencies[1]

    assert junit.configuration == "testImplementation"
    assert junit.artifact == "junit"
    assert junit.version == "4.13.2"


def test_extract_catalog_dependencies() -> None:
    """Extract version catalog references."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    content = """
    dependencies {
        implementation(libs.retrofit)
        testImplementation(libs.junit)
        ksp(libs.room.compiler)
    }
    """

    dependencies = extract_external_dependencies(module, content)

    assert len(dependencies) == 3

    assert dependencies[0].catalog_alias == "libs.retrofit"
    assert dependencies[1].catalog_alias == "libs.junit"
    assert dependencies[2].catalog_alias == "libs.room.compiler"

    assert dependencies[2].configuration == "ksp"
    assert dependencies[0].version is None


def test_ignore_plugin_aliases() -> None:
    """Do not classify plugin aliases as library dependencies."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    content = """
    plugins {
        alias(libs.plugins.android.application)
        alias(libs.plugins.kotlin.android)
    }
    """

    dependencies = extract_external_dependencies(module, content)

    assert dependencies == []


def test_module_without_build_file() -> None:
    """Return no dependencies when a build file is unavailable."""
    module = AndroidModule(
        name=":app",
        path="app",
    )

    assert extract_module_dependencies(module, "") == []
    assert extract_external_dependencies(module, "") == []


def test_scan_dependencies(tmp_path: Path) -> None:
    """Collect dependencies from multiple Gradle modules."""
    app = tmp_path / "app"
    app.mkdir()

    (app / "build.gradle.kts").write_text(
        """
        dependencies {
            implementation(project(":core"))
            implementation(libs.retrofit)
        }
        """,
        encoding="utf-8",
    )

    core = tmp_path / "core"
    core.mkdir()

    (core / "build.gradle.kts").write_text(
        """
        dependencies {
            implementation("junit:junit:4.13.2")
        }
        """,
        encoding="utf-8",
    )

    modules = [
        AndroidModule(
            name=":app",
            path="app",
            build_file="app/build.gradle.kts",
        ),
        AndroidModule(
            name=":core",
            path="core",
            build_file="core/build.gradle.kts",
        ),
    ]

    warnings: list[str] = []

    snapshot = scan_dependencies(tmp_path, modules, warnings)

    assert len(snapshot.module_dependencies) == 1
    assert len(snapshot.external_dependencies) == 2

    assert snapshot.module_dependencies[0].target_module == ":core"

    assert warnings == []


def test_missing_build_file(tmp_path: Path) -> None:
    """Report a warning instead of failing on a missing build file."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    warnings: list[str] = []

    snapshot = scan_dependencies(tmp_path, [module], warnings)

    assert snapshot.module_dependencies == []
    assert snapshot.external_dependencies == []
    assert len(warnings) == 1


def test_skip_comments_and_unrelated_calls():
    module = AndroidModule(name=":app", path="app", build_file="app/build.gradle")
    content = """
    url("https://example.org")
    // implementation("old:lib:1")
    /* api(project(":old"))
       ksp(libs.old) */
    println("debug:message")
    println(libs.other)
    println(project(":other"))
    debugImplementation("real:lib:2") // api(libs.invalid)
    api project(':core')
    kapt(libs.compiler)
    implementation(platform("example:bom:1"))
    """
    assert [d.target_module for d in extract_module_dependencies(module, content)] == [":core"]
    assert [d.configuration for d in extract_external_dependencies(module, content)] == [
        "debugImplementation",
        "platform",
        "kapt",
    ]
