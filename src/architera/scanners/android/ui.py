"""Static analysis of Android UI technologies and components."""

import re
from pathlib import Path, PurePosixPath

from architera.codebase.access import read_local_text
from architera.codebase.policy import AccessPolicy, CodebaseAccessError
from architera.models.android.module import AndroidModule
from architera.models.android.ui import ModuleUiMetrics, UiSnapshot
from architera.models.file import FileInventoryEntry
from architera.models.rules.testing import TestingRules
from architera.rules.loader import load_rules
from architera.scanners.android.modules import belongs_to_module
from architera.scanners.android.testing import classify_source_set, detect_source_set

COMPOSABLE_PATTERN = re.compile(r"@Composable\b")

ACTIVITY_PATTERN = re.compile(
    r"\b(?:AppCompatActivity|ComponentActivity|FragmentActivity|Activity)\b"
)

FRAGMENT_PATTERN = re.compile(r"\b(?:Fragment|DialogFragment|BottomSheetDialogFragment)\b")

CUSTOM_VIEW_PATTERN = re.compile(
    r"(?:extends|:)\s*(?:View|ViewGroup|FrameLayout|LinearLayout|ConstraintLayout)\b"
)

VIEW_BINDING_PATTERN = re.compile(r"\bViewBinding\b|import\s+[\w.]+\.databinding\.\w+Binding\b")

DATA_BINDING_PATTERN = re.compile(r"\b(?:DataBindingUtil|ViewDataBinding)\b|androidx\.databinding")


def is_xml_layout(file: FileInventoryEntry) -> bool:
    """Check whether a file is an Android XML layout resource."""
    if file.extension != ".xml":
        return False

    parts = PurePosixPath(file.path).parts

    return any(
        part == "res" and (parts[index + 1] == "layout" or parts[index + 1].startswith("layout-"))
        for index, part in enumerate(parts[:-1])
    )


def extract_build_feature(
    content: str,
    feature: str,
) -> bool | None:
    """Extract an explicitly declared Android build feature flag."""
    pattern = rf"\b{re.escape(feature)}\s*(?:=\s*)?(true|false)\b"
    match = re.search(pattern, content)

    if match is None:
        return None

    return match.group(1) == "true"


def analyze_source_file(
    content: str,
    file: FileInventoryEntry,
    metrics: ModuleUiMetrics,
) -> None:
    """Collect UI technology indicators from a source file."""
    path = file.path

    composable_count = len(COMPOSABLE_PATTERN.findall(content))

    if composable_count or "androidx.compose." in content:
        metrics.compose_files.append(path)
        metrics.composable_count += composable_count

    if ACTIVITY_PATTERN.search(content):
        metrics.activity_files.append(path)

    if FRAGMENT_PATTERN.search(content):
        metrics.fragment_files.append(path)

    if CUSTOM_VIEW_PATTERN.search(content):
        metrics.custom_view_files.append(path)

    if DATA_BINDING_PATTERN.search(content):
        metrics.data_binding_files.append(path)

    if VIEW_BINDING_PATTERN.search(content):
        metrics.view_binding_files.append(path)


def scan_ui(
    root: Path,
    modules: list[AndroidModule],
    inventory: list[FileInventoryEntry],
    warnings: list[str],
    *,
    include_sources: bool = True,
) -> UiSnapshot:
    """Collect UI technology metrics across Android project modules."""
    rules = load_rules("android/testing.yaml", TestingRules)
    snapshot = UiSnapshot()
    module_paths = {module.path for module in modules}

    for module in modules:
        metrics = ModuleUiMetrics(module=module.name)

        if module.build_file is not None:
            try:
                content = (root / module.build_file).read_text(encoding="utf-8")

                metrics.compose_enabled = extract_build_feature(content, "compose")
                metrics.view_binding_enabled = extract_build_feature(content, "viewBinding")
                metrics.data_binding_enabled = extract_build_feature(content, "dataBinding")

                metrics.evidence.append(module.build_file)

            except (OSError, UnicodeError) as error:
                warnings.append(f"Unable to read build file {module.build_file}: {error}")

        for file in inventory:
            if not belongs_to_module(file.path, module.path, module_paths):
                continue

            source_set = detect_source_set(file.path, module.path)
            if source_set and classify_source_set(source_set, rules) != "production":
                continue

            if is_xml_layout(file):
                metrics.xml_layout_files.append(file.path)
                continue

            if not include_sources or file.extension not in {".kt", ".java"}:
                continue

            try:
                content = read_local_text(root, file.path, AccessPolicy())

                analyze_source_file(content, file, metrics)

            except CodebaseAccessError:
                warnings.append("Unable to safely read a UI source file.")

        if include_sources:
            finalize_ui(metrics)
        snapshot.modules.append(metrics)

    return snapshot


def finalize_ui(metrics: ModuleUiMetrics) -> None:
    """Combine build, layout, and production source evidence."""
    metrics.evidence = sorted(
        set(metrics.evidence)
        | set(metrics.xml_layout_files)
        | set(metrics.compose_files)
        | set(metrics.activity_files)
        | set(metrics.fragment_files)
        | set(metrics.custom_view_files)
        | set(metrics.view_binding_files)
        | set(metrics.data_binding_files)
    )
