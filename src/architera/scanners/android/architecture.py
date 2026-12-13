"""Static analysis of Android architectural components and patterns."""

import re
from pathlib import Path, PurePosixPath

from architera.models.android.architecture import (
    ArchitectureSnapshot,
    ModuleArchitectureMetrics,
)
from architera.models.android.module import AndroidModule
from architera.models.file import FileInventoryEntry
from architera.scanners.android.modules import belongs_to_module

COMPONENT_PATTERNS: dict[str, re.Pattern[str]] = {
    "view_model_files": re.compile(r"\b(?:ViewModel|AndroidViewModel)\b"),
    "repository_files": re.compile(r"\b(?:class|interface|object)\s+\w*Repository\w*\b"),
    "use_case_files": re.compile(r"\b(?:class|interface|object)\s+\w*(?:UseCase|Interactor)\w*\b"),
    "data_source_files": re.compile(r"\b(?:class|interface|object)\s+\w*DataSource\w*\b"),
    "mapper_files": re.compile(r"\b(?:class|interface|object)\s+\w*Mapper\w*\b"),
    "network_files": re.compile(r"\b(?:retrofit2|okhttp3|io\.ktor\.client|HttpURLConnection)\b"),
    "database_files": re.compile(
        r"\b(?:androidx\.room|android\.database|"
        r"app\.cash\.sqldelight|com\.squareup\.sqldelight|"
        r"net\.sqlcipher)\b"
    ),
}


DI_FRAMEWORK_PATTERNS: dict[str, re.Pattern[str]] = {
    "Hilt": re.compile(r"\bdagger\.hilt\b|@HiltViewModel\b"),
    "Dagger": re.compile(r"\bdagger\.(?!hilt\b)"),
    "Koin": re.compile(r"\borg\.koin\b"),
}


ARCHITECTURAL_LAYERS = {
    "presentation",
    "domain",
    "data",
    "network",
    "database",
    "ui",
    "di",
    "usecase",
    "repository",
    "datasource",
}


def detect_layers(file_path: str) -> set[str]:
    """Detect conventional architectural layers from directory names."""
    parts = PurePosixPath(file_path).parent.parts

    return {part.lower() for part in parts if part.lower() in ARCHITECTURAL_LAYERS}


def analyze_architecture_file(
    content: str,
    file: FileInventoryEntry,
    metrics: ModuleArchitectureMetrics,
) -> None:
    """Collect architectural indicators from a source file."""
    path = file.path

    for field_name, pattern in COMPONENT_PATTERNS.items():
        if pattern.search(content):
            getattr(metrics, field_name).append(path)

    detected_frameworks = [
        framework for framework, pattern in DI_FRAMEWORK_PATTERNS.items() if pattern.search(content)
    ]

    if detected_frameworks:
        metrics.dependency_injection_files.append(path)
        metrics.dependency_injection_frameworks.extend(detected_frameworks)

    parts = PurePosixPath(path).parent.parts

    if "domain" in parts and ("model" in parts or "models" in parts):
        metrics.domain_model_files.append(path)

    metrics.detected_layers.extend(detect_layers(path))


def finalize_metrics(
    metrics: ModuleArchitectureMetrics,
) -> ModuleArchitectureMetrics:
    """Deduplicate architectural indicators and collect evidence."""
    metrics.dependency_injection_frameworks = sorted(set(metrics.dependency_injection_frameworks))

    metrics.detected_layers = sorted(set(metrics.detected_layers))

    evidence: set[str] = set()

    for field_name in COMPONENT_PATTERNS:
        evidence.update(getattr(metrics, field_name))

    evidence.update(metrics.domain_model_files)
    evidence.update(metrics.dependency_injection_files)

    metrics.evidence = sorted(evidence)

    return metrics


def scan_architecture(
    root: Path,
    modules: list[AndroidModule],
    inventory: list[FileInventoryEntry],
    warnings: list[str],
) -> ArchitectureSnapshot:
    """Collect architectural indicators across Android project modules."""
    snapshot = ArchitectureSnapshot()
    module_paths = {module.path for module in modules}

    for module in modules:
        metrics = ModuleArchitectureMetrics(module=module.name)

        for file in inventory:
            if file.extension not in {".kt", ".java"}:
                continue

            if not belongs_to_module(file.path, module.path, module_paths):
                continue

            relative_path = PurePosixPath(file.path).relative_to(PurePosixPath(module.path))

            parts = relative_path.parts

            if len(parts) >= 2 and parts[0] == "src":
                source_set = parts[1].lower()

                if source_set.startswith(("test", "androidtest")) or source_set.endswith("test"):
                    continue

            try:
                content = (root / file.path).read_text(encoding="utf-8")

                analyze_architecture_file(content, file, metrics)

            except (OSError, UnicodeError) as error:
                warnings.append(f"Unable to analyze architecture file {file.path}: {error}")

        snapshot.modules.append(finalize_metrics(metrics))

    return snapshot
