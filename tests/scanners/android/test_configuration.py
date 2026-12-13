"""Tests for Android and Gradle build configuration analysis."""

from pathlib import Path

import pytest

from architera.models.android.configuration import ConfigurationSnapshot
from architera.models.android.module import AndroidModule
from architera.scanners.android.configuration import (
    analyze_module_configuration,
    analyze_version_catalog,
    extract_gradle_version,
    extract_integer,
    extract_java_version,
    extract_jvm_target,
    extract_named_entries,
    extract_plugin_version,
    extract_string,
    scan_configuration,
)
from architera.scanners.common.files import scan_files


def test_extract_string() -> None:
    """Extract string properties from Kotlin and Groovy DSL."""
    assert (
        extract_string(
            'namespace = "com.example.app"',
            "namespace",
        )
        == "com.example.app"
    )

    assert (
        extract_string(
            "namespace 'com.example.app'",
            "namespace",
        )
        == "com.example.app"
    )


def test_extract_missing_string() -> None:
    """Return no value for an undefined property."""
    assert extract_string("", "namespace") is None


def test_extract_integer() -> None:
    """Extract explicitly declared SDK versions."""
    content = """
    android {
        compileSdk = 35

        defaultConfig {
            minSdk = 24
            targetSdk = 35
        }
    }
    """

    assert extract_integer(content, "compileSdk") == 35
    assert extract_integer(content, "minSdk") == 24
    assert extract_integer(content, "targetSdk") == 35


def test_extract_legacy_sdk_configuration() -> None:
    """Support SDK properties declared using legacy Groovy syntax."""
    content = """
    android {
        compileSdkVersion 30

        defaultConfig {
            minSdkVersion 21
            targetSdkVersion 30
        }
    }
    """

    assert extract_integer(content, "compileSdk", "compileSdkVersion") == 30

    assert extract_integer(content, "minSdk", "minSdkVersion") == 21

    assert extract_integer(content, "targetSdk", "targetSdkVersion") == 30


def test_unresolved_sdk_reference() -> None:
    """Do not invent values for dynamic SDK references."""
    content = "compileSdk = libs.versions.compileSdk.get().toInt()"

    assert extract_integer(content, "compileSdk") is None


def test_extract_java_version() -> None:
    """Extract Java compatibility versions."""
    assert extract_java_version("sourceCompatibility = JavaVersion.VERSION_17") == "17"

    assert extract_java_version("sourceCompatibility JavaVersion.VERSION_1_8") == "1.8"

    assert extract_java_version("") is None


def test_extract_jvm_target() -> None:
    """Extract Kotlin JVM targets from supported declarations."""
    assert extract_jvm_target('jvmTarget = "17"') == "17"

    assert extract_jvm_target("jvmTarget.set(JvmTarget.JVM_21)") == "21"

    assert extract_jvm_target("") is None


def test_extract_build_types() -> None:
    """Extract explicitly configured build types."""
    content = """
    buildTypes {
        debug {
            isDebuggable = true
        }

        release {
            isMinifyEnabled = true
        }
    }
    """

    assert extract_named_entries(content, "buildTypes") == ["debug", "release"]


def test_extract_product_flavors() -> None:
    """Extract named product flavor declarations."""
    content = """
    productFlavors {
        create("free") {
            dimension = "version"
        }

        create("premium") {
            dimension = "version"
        }
    }
    """

    assert extract_named_entries(content, "productFlavors") == ["free", "premium"]


def test_missing_configuration_block() -> None:
    """Return no entries for an undefined configuration block."""
    assert extract_named_entries("android {}", "buildTypes") == []


def test_extract_gradle_version() -> None:
    """Extract Gradle versions from wrapper distribution URLs."""
    assert (
        extract_gradle_version(
            "distributionUrl=https://services.gradle.org/distributions/gradle-8.12-bin.zip"
        )
        == "8.12"
    )

    assert (
        extract_gradle_version(
            "distributionUrl=https://services.gradle.org/distributions/gradle-8.12-all.zip"
        )
        == "8.12"
    )

    assert extract_gradle_version("") is None


def test_extract_plugin_version() -> None:
    """Extract directly declared Gradle plugin versions."""
    content = """
    plugins {
        id("com.android.application") version "8.9.0"
        id("org.jetbrains.kotlin.android") version "2.1.20"
    }
    """

    assert extract_plugin_version(content, "com.android.application") == "8.9.0"

    assert extract_plugin_version(content, "org.jetbrains.kotlin.android") == "2.1.20"

    assert extract_plugin_version(content, "unknown.plugin") is None


def test_analyze_version_catalog() -> None:
    """Resolve plugin versions through version catalog references."""
    content = """
    [versions]
    agp = "8.9.0"
    kotlin = "2.1.20"

    [plugins]
    android-application = {
        id = "com.android.application", version.ref = "agp"
    }
    kotlin-android = {
        id = "org.jetbrains.kotlin.android", version.ref = "kotlin"
    }
    """

    # TOML inline tables must be written on a single line.
    content = """
    [versions]
    agp = "8.9.0"
    kotlin = "2.1.20"

    [plugins]
    android-application = { id = "com.android.application", version.ref = "agp" }
    kotlin-android = { id = "org.jetbrains.kotlin.android", version.ref = "kotlin" }
    """

    snapshot = ConfigurationSnapshot()

    analyze_version_catalog(content, snapshot)

    assert snapshot.agp_version == "8.9.0"
    assert snapshot.kotlin_version == "2.1.20"


def test_analyze_direct_catalog_versions() -> None:
    """Extract plugin versions declared directly in a version catalog."""
    content = """
    [plugins]
    android = { id = "com.android.library", version = "8.9.0" }
    kotlin = { id = "org.jetbrains.kotlin.jvm", version = "2.1.20" }
    """

    snapshot = ConfigurationSnapshot()

    analyze_version_catalog(content, snapshot)

    assert snapshot.agp_version == "8.9.0"
    assert snapshot.kotlin_version == "2.1.20"


def test_unresolved_catalog_version() -> None:
    """Keep unresolved version catalog references unknown."""
    content = """
    [plugins]
    android = { id = "com.android.application", version.ref = "missing" }
    """

    snapshot = ConfigurationSnapshot()

    analyze_version_catalog(content, snapshot)

    assert snapshot.agp_version is None


def test_analyze_module_configuration() -> None:
    """Collect module-level SDK and build configuration."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    content = """
    android {
        namespace = "com.example.app"
        compileSdk = 35

        defaultConfig {
            minSdk = 24
            targetSdk = 35
        }

        compileOptions {
            sourceCompatibility = JavaVersion.VERSION_17
        }

        kotlinOptions {
            jvmTarget = "17"
        }

        buildFeatures {
            compose = true
            viewBinding = false
        }

        buildTypes {
            release {
                isMinifyEnabled = true
            }
        }
    }
    """

    configuration = analyze_module_configuration(module, content)

    assert configuration.module == ":app"
    assert configuration.namespace == "com.example.app"

    assert configuration.compile_sdk == 35
    assert configuration.min_sdk == 24
    assert configuration.target_sdk == 35

    assert configuration.java_version == "17"
    assert configuration.jvm_target == "17"

    assert configuration.build_types == ["release"]

    assert configuration.build_features == {
        "compose": True,
        "viewBinding": False,
    }

    assert configuration.evidence == ["app/build.gradle.kts"]


def test_scan_configuration(tmp_path: Path) -> None:
    """Collect repository-wide and module-level configuration."""
    wrapper_dir = tmp_path / "gradle/wrapper"
    wrapper_dir.mkdir(parents=True)

    (wrapper_dir / "gradle-wrapper.properties").write_text(
        "distributionUrl=https://services.gradle.org/distributions/gradle-8.12-bin.zip",
        encoding="utf-8",
    )

    (tmp_path / "gradle/libs.versions.toml").write_text(
        """
        [versions]
        agp = "8.9.0"
        kotlin = "2.1.20"

        [plugins]
        android = { id = "com.android.application", version.ref = "agp" }
        kotlin = { id = "org.jetbrains.kotlin.android", version.ref = "kotlin" }
        """,
        encoding="utf-8",
    )

    app = tmp_path / "app"
    app.mkdir()

    (app / "build.gradle.kts").write_text(
        """
        android {
            namespace = "com.example.app"
            compileSdk = 35

            defaultConfig {
                minSdk = 24
                targetSdk = 35
            }
        }
        """,
        encoding="utf-8",
    )

    build_src = tmp_path / "buildSrc/src/main/kotlin"
    build_src.mkdir(parents=True)

    (build_src / "BuildConfig.kt").write_text(
        "object BuildConfig",
        encoding="utf-8",
    )

    build_logic = tmp_path / "build-logic"
    build_logic.mkdir()

    (build_logic / "build.gradle.kts").write_text(
        "",
        encoding="utf-8",
    )

    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    warnings: list[str] = []
    inventory = scan_files(tmp_path, warnings)

    snapshot = scan_configuration(tmp_path, [module], inventory, warnings)

    assert snapshot.gradle_version == "8.12"
    assert snapshot.agp_version == "8.9.0"
    assert snapshot.kotlin_version == "2.1.20"

    assert snapshot.uses_version_catalog is True
    assert snapshot.uses_build_src is True
    assert snapshot.uses_convention_plugins is True

    assert snapshot.version_catalog_files == ["gradle/libs.versions.toml"]

    assert len(snapshot.modules) == 1
    assert snapshot.modules[0].min_sdk == 24
    assert snapshot.modules[0].target_sdk == 35

    assert "app/build.gradle.kts" in snapshot.evidence
    assert "gradle/libs.versions.toml" in snapshot.evidence

    assert warnings == []


def test_invalid_version_catalog(tmp_path: Path) -> None:
    """Report malformed TOML without failing the repository scan."""
    gradle_dir = tmp_path / "gradle"
    gradle_dir.mkdir()

    (gradle_dir / "libs.versions.toml").write_text(
        "[invalid",
        encoding="utf-8",
    )

    warnings: list[str] = []
    inventory = scan_files(tmp_path, warnings)

    snapshot = scan_configuration(tmp_path, [], inventory, warnings)

    assert snapshot.agp_version is None
    assert snapshot.kotlin_version is None

    assert len(warnings) == 1
    assert "libs.versions.toml" in warnings[0]


def test_missing_module_build_file(tmp_path: Path) -> None:
    """Report missing module build files without crashing."""
    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    warnings: list[str] = []

    snapshot = scan_configuration(tmp_path, [module], [], warnings)

    assert snapshot.modules == []
    assert len(warnings) == 1


@pytest.mark.parametrize(
    "content",
    [
        "plugins = []",
        "versions = 3",
        '[plugins]\nandroid = { id = 1, version = "1" }',
        '[plugins]\nandroid = { id = "com.android.application", version.ref = [] }',
    ],
)
def test_unexpected_catalog_shapes_warn_and_continue(tmp_path, content):
    (tmp_path / "libs.versions.toml").write_text(content)
    (tmp_path / "gradle-wrapper.properties").write_text("distributionUrl=gradle-8.12-bin.zip")
    warnings = []
    result = scan_configuration(tmp_path, [], scan_files(tmp_path), warnings)
    assert result.gradle_version == "8.12"
    assert len(warnings) == 1
    assert "libs.versions.toml" in warnings[0]
