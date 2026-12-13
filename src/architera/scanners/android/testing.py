"""Configurable static analysis of Android project testing."""

import re
from pathlib import Path, PurePosixPath

from architera.models.android.module import AndroidModule
from architera.models.android.testing import (
    ModuleTestingMetrics,
    TestingSnapshot,
)
from architera.models.file import FileInventoryEntry
from architera.models.rules.testing import TestingRules
from architera.rules.loader import load_rules
from architera.scanners.android.modules import belongs_to_module


def detect_source_set(
    file_path: str,
    module_path: str,
) -> str | None:
    """Identify a conventional Gradle source set."""
    relative_path = PurePosixPath(file_path).relative_to(PurePosixPath(module_path))

    parts = relative_path.parts

    if len(parts) < 3 or parts[0] != "src":
        return None

    return parts[1]


def classify_source_set(
    source_set: str,
    rules: TestingRules,
) -> str:
    """Classify a source set using configured detection rules."""
    for category, patterns in rules.source_sets.items():
        if any(re.search(pattern, source_set, re.IGNORECASE) for pattern in patterns):
            return category

    return "production"


def analyze_test_file(
    content: str,
    file: FileInventoryEntry,
    metrics: ModuleTestingMetrics,
    rules: TestingRules,
) -> None:
    """Detect testing frameworks using configured patterns."""
    for framework in rules.frameworks:
        matched = any(re.search(pattern, content) for pattern in framework.patterns)

        if not matched:
            continue

        metrics.test_frameworks.append(framework.name)

        if framework.category == "compose":
            metrics.compose_test_files.append(file.path)

        elif framework.category == "espresso":
            metrics.espresso_test_files.append(file.path)


def scan_testing(
    root: Path,
    modules: list[AndroidModule],
    inventory: list[FileInventoryEntry],
    warnings: list[str],
) -> TestingSnapshot:
    """Collect configurable testing metrics across project modules."""
    rules = load_rules(
        "android/testing.yaml",
        TestingRules,
    )

    snapshot = TestingSnapshot()
    module_paths = {module.path for module in modules}

    for module in modules:
        metrics = ModuleTestingMetrics(module=module.name)

        for file in inventory:
            if file.extension not in {".kt", ".java"}:
                continue

            if not belongs_to_module(file.path, module.path, module_paths):
                continue

            source_set = detect_source_set(file.path, module.path)

            if source_set is None:
                continue

            source_type = classify_source_set(source_set, rules)

            if source_type == "production":
                metrics.production_file_count += 1
                continue

            if source_type == "instrumentation_test":
                metrics.instrumentation_test_files.append(file.path)

            elif source_type == "unit_test":
                metrics.unit_test_files.append(file.path)

            else:
                warnings.append(f"Unsupported test source category: {source_type}")
                continue

            try:
                content = (root / file.path).read_text(encoding="utf-8")

                analyze_test_file(content, file, metrics, rules)

            except (OSError, UnicodeError) as error:
                warnings.append(f"Unable to analyze test file {file.path}: {error}")

        metrics.test_frameworks = sorted(set(metrics.test_frameworks))

        metrics.compose_test_files = sorted(set(metrics.compose_test_files))

        metrics.espresso_test_files = sorted(set(metrics.espresso_test_files))

        metrics.evidence = sorted(
            set(metrics.unit_test_files)
            | set(metrics.instrumentation_test_files)
            | set(metrics.compose_test_files)
            | set(metrics.espresso_test_files)
        )

        snapshot.modules.append(metrics)

    return snapshot
