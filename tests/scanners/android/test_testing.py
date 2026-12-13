"""Tests for configurable Android testing analysis."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from architera.models.android.module import AndroidModule
from architera.models.android.testing import ModuleTestingMetrics
from architera.models.file import FileInventoryEntry
from architera.models.rules.testing import (
    TestingFrameworkRule as FrameworkRule,
)
from architera.models.rules.testing import (
    TestingRules as RuleConfig,
)
from architera.rules.loader import load_rules
from architera.scanners.android.testing import (
    analyze_test_file,
    classify_source_set,
    detect_source_set,
    scan_testing,
)
from architera.scanners.common.files import scan_files


@pytest.fixture
def testing_rules() -> RuleConfig:
    """Load bundled Android testing rules."""
    return load_rules("android/testing.yaml", RuleConfig)


def test_load_testing_rules(testing_rules: RuleConfig) -> None:
    """Load and validate bundled testing rules."""
    assert testing_rules.frameworks
    assert "unit_test" in testing_rules.source_sets
    assert "instrumentation_test" in testing_rules.source_sets

    framework_names = {framework.name for framework in testing_rules.frameworks}

    assert "JUnit 4" in framework_names
    assert "MockK" in framework_names
    assert "Espresso" in framework_names
    assert "Compose Testing" in framework_names


def test_invalid_regex_pattern() -> None:
    """Reject invalid regular expressions in framework rules."""
    with pytest.raises(ValidationError):
        FrameworkRule(
            name="Invalid framework",
            patterns=["["],
        )


def test_invalid_source_set_pattern() -> None:
    """Reject invalid source set classification patterns."""
    with pytest.raises(ValidationError):
        RuleConfig(
            frameworks=[],
            source_sets={
                "unit_test": ["["],
            },
        )


@pytest.mark.parametrize(
    ("source_set", "expected"),
    [
        ("main", "production"),
        ("debug", "production"),
        ("release", "production"),
        ("commonMain", "production"),
        ("test", "unit_test"),
        ("testDebug", "unit_test"),
        ("commonTest", "unit_test"),
        ("androidTest", "instrumentation_test"),
        ("androidTestDebug", "instrumentation_test"),
        ("androidInstrumentedTest", "instrumentation_test"),
    ],
)
def test_classify_source_set(
    source_set: str,
    expected: str,
    testing_rules: RuleConfig,
) -> None:
    """Classify production and test source sets."""
    assert classify_source_set(source_set, testing_rules) == expected


def test_detect_source_set() -> None:
    """Extract a source set from a module-relative path."""
    assert (
        detect_source_set(
            "app/src/main/kotlin/MainActivity.kt",
            "app",
        )
        == "main"
    )

    assert (
        detect_source_set(
            "app/src/test/kotlin/ChatTest.kt",
            "app",
        )
        == "test"
    )

    assert (
        detect_source_set(
            "app/src/androidTest/kotlin/ChatUiTest.kt",
            "app",
        )
        == "androidTest"
    )


def test_file_outside_source_set() -> None:
    """Ignore files outside conventional source sets."""
    assert (
        detect_source_set(
            "app/scripts/Helper.kt",
            "app",
        )
        is None
    )


def test_detect_unit_testing_frameworks(
    testing_rules: RuleConfig,
) -> None:
    """Detect JUnit and MockK usage."""
    file = FileInventoryEntry(
        path="app/src/test/kotlin/ChatTest.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import org.junit.Test
    import io.mockk.mockk
    """

    metrics = ModuleTestingMetrics(module=":app")

    analyze_test_file(content, file, metrics, testing_rules)

    assert set(metrics.test_frameworks) == {
        "JUnit 4",
        "MockK",
    }


def test_detect_compose_testing(
    testing_rules: RuleConfig,
) -> None:
    """Detect Compose UI testing indicators."""
    file = FileInventoryEntry(
        path="app/src/androidTest/kotlin/ChatUiTest.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import androidx.compose.ui.test.junit4.createComposeRule
    import androidx.compose.ui.test.onNodeWithText
    """

    metrics = ModuleTestingMetrics(module=":app")

    analyze_test_file(content, file, metrics, testing_rules)

    assert "Compose Testing" in metrics.test_frameworks
    assert metrics.compose_test_files == [file.path]


def test_detect_espresso(
    testing_rules: RuleConfig,
) -> None:
    """Detect Espresso UI testing indicators."""
    file = FileInventoryEntry(
        path="app/src/androidTest/kotlin/LoginTest.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import androidx.test.espresso.Espresso.onView
    """

    metrics = ModuleTestingMetrics(module=":app")

    analyze_test_file(content, file, metrics, testing_rules)

    assert "Espresso" in metrics.test_frameworks
    assert metrics.espresso_test_files == [file.path]


def test_custom_framework_rule() -> None:
    """Detect a framework without changing scanner implementation."""
    rules = RuleConfig(
        frameworks=[
            FrameworkRule(
                name="Custom Test Framework",
                patterns=[r"\bcom\.example\.testing\b"],
            ),
        ],
        source_sets={},
    )

    file = FileInventoryEntry(
        path="app/src/test/kotlin/CustomTest.kt",
        extension=".kt",
        size_bytes=100,
    )

    metrics = ModuleTestingMetrics(module=":app")

    analyze_test_file(
        "import com.example.testing.Test",
        file,
        metrics,
        rules,
    )

    assert metrics.test_frameworks == ["Custom Test Framework"]


def test_scan_testing(tmp_path: Path) -> None:
    """Collect production and test metrics across source sets."""
    app = tmp_path / "app"

    production_dir = app / "src/main/kotlin"
    production_dir.mkdir(parents=True)

    (production_dir / "ChatRepository.kt").write_text(
        "class ChatRepository",
        encoding="utf-8",
    )

    (production_dir / "ChatViewModel.kt").write_text(
        "class ChatViewModel",
        encoding="utf-8",
    )

    unit_test_dir = app / "src/test/kotlin"
    unit_test_dir.mkdir(parents=True)

    (unit_test_dir / "ChatRepositoryTest.kt").write_text(
        """
        import org.junit.Test
        import io.mockk.mockk
        """,
        encoding="utf-8",
    )

    instrumentation_dir = app / "src/androidTest/kotlin"
    instrumentation_dir.mkdir(parents=True)

    (instrumentation_dir / "ChatScreenTest.kt").write_text(
        """
        import org.junit.Test
        import androidx.compose.ui.test.junit4.createComposeRule
        """,
        encoding="utf-8",
    )

    module = AndroidModule(
        name=":app",
        path="app",
    )

    warnings: list[str] = []
    inventory = scan_files(tmp_path, warnings)

    snapshot = scan_testing(tmp_path, [module], inventory, warnings)

    assert len(snapshot.modules) == 1

    metrics = snapshot.modules[0]

    assert metrics.module == ":app"
    assert metrics.production_file_count == 2

    assert len(metrics.unit_test_files) == 1
    assert len(metrics.instrumentation_test_files) == 1
    assert len(metrics.compose_test_files) == 1
    assert len(metrics.espresso_test_files) == 0

    assert set(metrics.test_frameworks) == {
        "JUnit 4",
        "MockK",
        "Compose Testing",
    }

    assert metrics.coverage_percentage is None
    assert len(metrics.evidence) == 2
    assert warnings == []
