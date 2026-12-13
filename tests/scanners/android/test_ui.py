"""Tests for Android UI technology detection."""

from pathlib import Path

from architera.models.android.module import AndroidModule
from architera.models.android.ui import ModuleUiMetrics
from architera.models.file import FileInventoryEntry
from architera.scanners.android.ui import (
    analyze_source_file,
    extract_build_feature,
    is_xml_layout,
    scan_ui,
)
from architera.scanners.common.files import scan_files


def test_detect_xml_layout() -> None:
    """Identify Android XML layout resources."""
    file = FileInventoryEntry(
        path="app/src/main/res/layout/activity_main.xml",
        extension=".xml",
        size_bytes=100,
    )

    assert is_xml_layout(file)


def test_detect_layout_variant() -> None:
    """Identify XML layouts with resource qualifiers."""
    file = FileInventoryEntry(
        path="app/src/main/res/layout-land/activity_main.xml",
        extension=".xml",
        size_bytes=100,
    )

    assert is_xml_layout(file)


def test_ignore_non_layout_xml() -> None:
    """Do not classify other XML resources as layouts."""
    file = FileInventoryEntry(
        path="app/src/main/res/values/strings.xml",
        extension=".xml",
        size_bytes=100,
    )

    assert not is_xml_layout(file)


def test_extract_build_features() -> None:
    """Extract enabled and disabled Gradle build features."""
    content = """
    android {
        buildFeatures {
            compose = true
            viewBinding = true
            dataBinding = false
        }
    }
    """

    assert extract_build_feature(content, "compose") is True
    assert extract_build_feature(content, "viewBinding") is True
    assert extract_build_feature(content, "dataBinding") is False
    assert extract_build_feature(content, "buildConfig") is None


def test_extract_groovy_build_features() -> None:
    """Extract build features declared using Groovy DSL."""
    content = """
    buildFeatures {
        viewBinding true
        dataBinding false
    }
    """

    assert extract_build_feature(content, "viewBinding") is True
    assert extract_build_feature(content, "dataBinding") is False


def test_detect_compose() -> None:
    """Detect Compose source files and count composable annotations."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/ChatScreen.kt",
        extension=".kt",
        size_bytes=200,
    )

    content = """
    import androidx.compose.runtime.Composable

    @Composable
    fun ChatScreen() {}

    @Composable
    fun MessageBubble() {}
    """

    metrics = ModuleUiMetrics(module=":app")

    analyze_source_file(content, file, metrics)

    assert metrics.compose_files == [file.path]
    assert metrics.composable_count == 2


def test_detect_activity() -> None:
    """Detect Activity-related source files."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/MainActivity.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import androidx.activity.ComponentActivity

    class MainActivity : ComponentActivity()
    """

    metrics = ModuleUiMetrics(module=":app")

    analyze_source_file(content, file, metrics)

    assert metrics.activity_files == [file.path]


def test_detect_fragment() -> None:
    """Detect Fragment-related source files."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/ChatFragment.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import androidx.fragment.app.Fragment

    class ChatFragment : Fragment()
    """

    metrics = ModuleUiMetrics(module=":app")

    analyze_source_file(content, file, metrics)

    assert metrics.fragment_files == [file.path]


def test_detect_custom_view() -> None:
    """Detect direct inheritance from Android View classes."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/CustomView.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    class CustomView(context: Context) : View(context)
    """

    metrics = ModuleUiMetrics(module=":app")

    analyze_source_file(content, file, metrics)

    assert metrics.custom_view_files == [file.path]


def test_detect_view_binding() -> None:
    """Detect ViewBinding-related source files."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/ChatFragment.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import com.example.app.databinding.FragmentChatBinding

    class ChatFragment {
        lateinit var binding: FragmentChatBinding
    }
    """

    metrics = ModuleUiMetrics(module=":app")

    analyze_source_file(content, file, metrics)

    assert metrics.view_binding_files == [file.path]


def test_detect_data_binding() -> None:
    """Detect DataBinding-related source files."""
    file = FileInventoryEntry(
        path="app/src/main/kotlin/MainActivity.kt",
        extension=".kt",
        size_bytes=100,
    )

    content = """
    import androidx.databinding.DataBindingUtil
    """

    metrics = ModuleUiMetrics(module=":app")

    analyze_source_file(content, file, metrics)

    assert metrics.data_binding_files == [file.path]


def test_scan_ui(tmp_path: Path) -> None:
    """Collect UI metrics from an Android module."""
    app = tmp_path / "app"
    app.mkdir()

    (app / "build.gradle.kts").write_text(
        """
        android {
            buildFeatures {
                compose = true
                viewBinding = true
            }
        }
        """,
        encoding="utf-8",
    )

    source_dir = app / "src/main/kotlin"
    source_dir.mkdir(parents=True)

    (source_dir / "ChatScreen.kt").write_text(
        """
        import androidx.compose.runtime.Composable

        @Composable
        fun ChatScreen() {}
        """,
        encoding="utf-8",
    )

    layout_dir = app / "src/main/res/layout"
    layout_dir.mkdir(parents=True)

    (layout_dir / "activity_main.xml").write_text(
        "<LinearLayout />",
        encoding="utf-8",
    )

    module = AndroidModule(
        name=":app",
        path="app",
        build_file="app/build.gradle.kts",
    )

    warnings: list[str] = []
    inventory = scan_files(tmp_path, warnings)

    snapshot = scan_ui(tmp_path, [module], inventory, warnings)

    assert len(snapshot.modules) == 1

    metrics = snapshot.modules[0]

    assert metrics.module == ":app"
    assert metrics.compose_enabled is True
    assert metrics.view_binding_enabled is True
    assert metrics.data_binding_enabled is None

    assert len(metrics.compose_files) == 1
    assert len(metrics.xml_layout_files) == 1
    assert metrics.composable_count == 1

    assert "app/build.gradle.kts" in metrics.evidence
    assert "app/src/main/kotlin/ChatScreen.kt" in metrics.evidence
    assert "app/src/main/res/layout/activity_main.xml" in metrics.evidence

    assert warnings == []


def test_ui_ignores_test_only_sources_and_layouts(tmp_path):
    module = AndroidModule(name=":app", path="app")
    for source_set in ("testDebug", "androidTest", "commonTest", "androidInstrumentedTest"):
        root = tmp_path / "app/src" / source_set
        (root / "res/layout").mkdir(parents=True)
        (root / "res/layout/test.xml").write_text("<View/>")
        (root / "Screen.kt").write_text("import androidx.compose.ui.test.*\n@Composable fun T() {}")
    metrics = scan_ui(tmp_path, [module], scan_files(tmp_path), []).modules[0]
    assert not metrics.compose_files
    assert not metrics.xml_layout_files
    assert metrics.composable_count == 0
