"""Integration tests for the repository scanning pipeline."""

from pathlib import Path

import pytest

from architera.models.snapshot import RepositorySnapshot
from architera.models.technology import DetectedTechnology
from architera.scanners.repository import (
    is_android_project,
    scan_repository,
)


def test_is_android_project() -> None:
    """Identify repositories containing Android technology."""
    technologies = [
        DetectedTechnology(
            name="Android",
            category="platform",
            evidence=["app/src/main/AndroidManifest.xml"],
        ),
    ]

    assert is_android_project(technologies)


def test_android_detection_is_case_insensitive() -> None:
    """Identify Android technology regardless of capitalization."""
    technologies = [
        DetectedTechnology(
            name="android",
            category="platform",
            evidence=[],
        ),
    ]

    assert is_android_project(technologies)


def test_non_android_project() -> None:
    """Do not classify unrelated technologies as Android."""
    technologies = [
        DetectedTechnology(
            name="Python",
            category="ecosystem",
            evidence=["pyproject.toml"],
        ),
    ]

    assert not is_android_project(technologies)
    assert not is_android_project([])


def test_scan_python_repository(tmp_path: Path) -> None:
    """Scan a Python project without running Android scanners."""
    (tmp_path / "pyproject.toml").write_text(
        """
        [project]
        name = "example"
        version = "0.1.0"
        """,
        encoding="utf-8",
    )

    (tmp_path / "main.py").write_text(
        'print("Hello")\n',
        encoding="utf-8",
    )

    snapshot = scan_repository(tmp_path)

    assert snapshot.repository_name == tmp_path.name
    assert len(snapshot.files) == 2

    technologies = {technology.name for technology in snapshot.technologies}

    assert "Python" in technologies
    assert snapshot.android is None

    python_statistics = next(
        language for language in snapshot.languages if language.language == "Python"
    )

    assert python_statistics.file_count == 1
    assert python_statistics.line_count == 1
    assert snapshot.warnings == []


def test_scan_empty_repository(tmp_path: Path) -> None:
    """Return a valid snapshot for an empty directory."""
    snapshot = scan_repository(tmp_path)

    assert snapshot.repository_name == tmp_path.name
    assert snapshot.files == []
    assert snapshot.languages == []
    assert snapshot.technologies == []
    assert snapshot.android is None
    assert snapshot.warnings == []


def test_scan_invalid_repository(tmp_path: Path) -> None:
    """Reject a repository path that does not exist."""
    with pytest.raises(NotADirectoryError):
        scan_repository(tmp_path / "missing")


def test_scan_file_as_repository(tmp_path: Path) -> None:
    """Reject a regular file as a repository root."""
    file = tmp_path / "main.py"
    file.write_text("print('Hello')", encoding="utf-8")

    with pytest.raises(NotADirectoryError):
        scan_repository(file)


@pytest.fixture
def android_repository(tmp_path: Path) -> Path:
    """Create a minimal Android project for integration testing."""
    (tmp_path / "settings.gradle.kts").write_text(
        'include(":app")',
        encoding="utf-8",
    )

    app = tmp_path / "app"
    app.mkdir()

    (app / "build.gradle.kts").write_text(
        """
        plugins {
            id("com.android.application") version "8.9.0"
        }

        android {
            namespace = "com.example.app"
            compileSdk = 35

            defaultConfig {
                minSdk = 24
                targetSdk = 35
            }

            buildFeatures {
                compose = true
            }
        }

        dependencies {
            implementation("com.squareup.retrofit2:retrofit:2.9.0")
        }
        """,
        encoding="utf-8",
    )

    source_dir = app / "src/main/kotlin"
    source_dir.mkdir(parents=True)

    (app / "src/main/AndroidManifest.xml").write_text(
        "<manifest />",
        encoding="utf-8",
    )

    (source_dir / "ChatScreen.kt").write_text(
        """
        import androidx.compose.runtime.Composable

        @Composable
        fun ChatScreen() {}
        """,
        encoding="utf-8",
    )

    (source_dir / "ChatRepository.kt").write_text(
        "interface ChatRepository",
        encoding="utf-8",
    )

    test_dir = app / "src/test/kotlin"
    test_dir.mkdir(parents=True)

    (test_dir / "ChatRepositoryTest.kt").write_text(
        """
        import org.junit.Test

        class ChatRepositoryTest
        """,
        encoding="utf-8",
    )

    return tmp_path


def test_scan_android_repository(
    android_repository: Path,
) -> None:
    """Run all specialized Android scanners."""
    snapshot = scan_repository(android_repository)

    assert snapshot.android is not None

    android = snapshot.android

    assert len(android.modules) == 1

    module = android.modules[0]

    assert module.name == ":app"
    assert module.module_type == "android_application"
    assert module.kotlin_file_count == 3

    assert len(android.dependencies.external_dependencies) == 1

    dependency = android.dependencies.external_dependencies[0]

    assert dependency.artifact == "retrofit"
    assert dependency.version == "2.9.0"

    ui = android.ui.modules[0]

    assert ui.compose_enabled is True
    assert ui.composable_count == 1
    assert len(ui.compose_files) == 1

    architecture = android.architecture.modules[0]

    assert architecture.repository_files == ["app/src/main/kotlin/ChatRepository.kt"]

    testing = android.testing.modules[0]

    assert testing.production_file_count == 2
    assert len(testing.unit_test_files) == 1
    assert "JUnit 4" in testing.test_frameworks

    configuration = android.configuration

    assert configuration.agp_version == "8.9.0"
    assert configuration.modules[0].min_sdk == 24
    assert configuration.modules[0].target_sdk == 35
    assert configuration.modules[0].compile_sdk == 35

    assert snapshot.warnings == []
    assert android.warnings == []


def test_snapshot_json_round_trip(
    android_repository: Path,
) -> None:
    """Preserve repository snapshot data through JSON serialization."""
    snapshot = scan_repository(android_repository)

    serialized = snapshot.model_dump_json()

    restored = RepositorySnapshot.model_validate_json(serialized)

    assert restored == snapshot


def test_snapshot_file_round_trip(
    android_repository: Path,
    tmp_path: Path,
) -> None:
    """Save and restore a repository snapshot from disk."""
    snapshot = scan_repository(android_repository)

    output = tmp_path / "snapshot.json"

    output.write_text(
        snapshot.model_dump_json(indent=2),
        encoding="utf-8",
    )

    restored = RepositorySnapshot.model_validate_json(output.read_text(encoding="utf-8"))

    assert restored == snapshot
    assert restored.android is not None
    assert restored.schema_version == snapshot.schema_version
