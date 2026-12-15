"""Production source evidence and conventional Android architecture hints."""

from pathlib import Path, PurePosixPath

from architera.codebase.access import read_local_text
from architera.codebase.policy import AccessPolicy
from architera.models.android.architecture import (
    ArchitectureSnapshot,
    FileArchitecture,
    ModuleArchitectureMetrics,
)
from architera.models.android.module import AndroidModule
from architera.models.android.ui import UiSnapshot
from architera.models.file import FileInventoryEntry
from architera.models.rules.testing import TestingRules
from architera.rules.loader import load_rules
from architera.scanners.android.coupling import (
    DATABASE_PACKAGES,
    DECLARATIONS,
    NETWORK_PACKAGES,
    frameworks,
    infer_dependencies,
)
from architera.scanners.android.modules import enclosing_module
from architera.scanners.android.testing import classify_source_set, detect_source_set
from architera.scanners.android.ui import analyze_source_file, finalize_ui
from architera.scanners.source.structure import MAX_FACTS, parse_source

NETWORK_PREFIXES = tuple(p + "." for p in NETWORK_PACKAGES)
DATABASE_PREFIXES = tuple(p + "." for p in DATABASE_PACKAGES)
MAX_FILES = 5000
MAX_TOTAL_FACTS = 100_000
NAME_HINTS = {
    "repository_files": ("Repository",),
    "use_case_files": ("UseCase", "Interactor"),
    "data_source_files": ("DataSource",),
    "mapper_files": ("Mapper",),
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
LAYER_GROUPS = {
    "ui": "presentation",
    "usecase": "domain",
    "repository": "data",
    "datasource": "data",
    "network": "data",
    "database": "data",
}


def detect_layers(file_path: str) -> set[str]:
    """Preserve conventional directory labels as hints, not verified boundaries."""
    return {
        part.lower()
        for part in PurePosixPath(file_path).parent.parts
        if part.lower() in ARCHITECTURAL_LAYERS
    }


def analyze_architecture_file(
    content: str,
    file: FileInventoryEntry,
    metrics: ModuleArchitectureMetrics,
    *,
    limit: int = MAX_FACTS,
) -> FileArchitecture:
    """Derive the existing file lists from syntax rather than arbitrary text."""
    facts, status = parse_source(content, file.extension, limit)
    path = file.path
    source = FileArchitecture(path=path, status=status, facts=facts)
    if status == "limited":
        source.limitation = "Parsing or extraction limit reached."
    elif status == "partial":
        source.limitation = "Syntax recovery was required."
    layers = detect_layers(path)
    metrics.detected_layers.extend(layers)
    hints = layers | (set(source.package.lower().split(".")) & ARCHITECTURAL_LAYERS)
    source.layer_hints = sorted({LAYER_GROUPS.get(item, item) for item in hints})
    parts = PurePosixPath(path).parent.parts
    if "domain" in parts and {"model", "models"}.intersection(parts):
        metrics.domain_model_files.append(path)

    declarations = {fact.name for fact in facts if fact.kind in DECLARATIONS - {"global"}}
    for field, tokens in NAME_HINTS.items():
        if any(token in name for name in declarations for token in tokens):
            getattr(metrics, field).append(path)

    names = {fact.type_name or fact.name for fact in facts if fact.kind != "package"}
    short = {name.rsplit(".", 1)[-1] for name in names}
    if short & {"ViewModel", "AndroidViewModel"}:
        metrics.view_model_files.append(path)
    # Preserve the existing disclosure categories. Expanded framework detection
    # belongs only to local facts and explicitly authorized structural summaries.
    if any(n.startswith(NETWORK_PREFIXES) for n in names) or "HttpURLConnection" in short:
        metrics.network_files.append(path)
    if any(n.startswith(DATABASE_PREFIXES) for n in names):
        metrics.database_files.append(path)
    di = {
        label
        for name in names
        if name.startswith(("dagger.", "org.koin."))
        for label in frameworks(name)
    }
    if "HiltViewModel" in short:
        di.add("Hilt")
    if di:
        metrics.dependency_injection_files.append(path)
        metrics.dependency_injection_frameworks.extend(sorted(di))
    return source


def finalize_metrics(metrics: ModuleArchitectureMetrics) -> ModuleArchitectureMetrics:
    """Deduplicate architectural indicators and collect evidence."""
    metrics.dependency_injection_frameworks = sorted(set(metrics.dependency_injection_frameworks))
    metrics.detected_layers = sorted(set(metrics.detected_layers))
    evidence = set(
        metrics.domain_model_files
        + metrics.dependency_injection_files
        + metrics.view_model_files
        + metrics.network_files
        + metrics.database_files
    )
    for field in NAME_HINTS:
        evidence.update(getattr(metrics, field))
    metrics.evidence = sorted(evidence)
    return metrics


def scan_architecture(
    root: Path,
    modules: list[AndroidModule],
    inventory: list[FileInventoryEntry],
    warnings: list[str],
    *,
    ui: UiSnapshot | None = None,
) -> ArchitectureSnapshot:
    """Read each production file once for structure and optional UI metrics."""
    by_path = {module.path: ModuleArchitectureMetrics(module=module.name) for module in modules}
    # Legacy Android trees may predate Gradle. Keep unattributed evidence local.
    if not modules and any(f.extension in {".kt", ".java"} for f in inventory):
        by_path["."] = ModuleArchitectureMetrics(module="<unassigned>")
    ui_metrics = {item.module: item for item in ui.modules} if ui else {}
    rules = load_rules("android/testing.yaml", TestingRules)
    policy = AccessPolicy()
    remaining = MAX_TOTAL_FACTS
    attempts = 0
    for file in inventory:
        if file.extension not in {".kt", ".java"}:
            continue
        module_path = enclosing_module(file.path, by_path)
        if module_path is None:
            continue
        source_set = detect_source_set(file.path, module_path)
        if source_set and classify_source_set(source_set, rules) != "production":
            continue
        metrics = by_path[module_path]
        exhausted = attempts >= MAX_FILES or remaining <= 0
        if not policy.permits_path(file.path) or (exhausted and ui is None):
            metrics.coverage["skipped"] = metrics.coverage.get("skipped", 0) + 1
            continue
        try:
            content = read_local_text(root, file.path, policy)
        except ValueError:
            source = FileArchitecture(
                path=file.path,
                status="skipped",
                limitation="Access policy, encoding, file size or read failure.",
            )
        else:
            if metrics.module in ui_metrics:
                analyze_source_file(content, file, ui_metrics[metrics.module])
            if exhausted:
                metrics.coverage["skipped"] = metrics.coverage.get("skipped", 0) + 1
                continue
            attempts += 1
            try:
                source = analyze_architecture_file(
                    content, file, metrics, limit=min(MAX_FACTS, remaining)
                )
            except Exception:
                # A grammar failure is file-local. Never propagate native/parser diagnostics.
                source = FileArchitecture(
                    path=file.path, status="failed", limitation="Parser failure."
                )
            remaining -= len(source.facts)
        metrics.sources.append(source)
        metrics.coverage[source.status] = metrics.coverage.get(source.status, 0) + 1

    snapshot = ArchitectureSnapshot(modules=[finalize_metrics(m) for m in by_path.values()])
    infer_dependencies(snapshot.modules)
    for item in ui_metrics.values():
        finalize_ui(item)
    for module in snapshot.modules:
        if set(module.coverage) - {"parsed"}:
            warnings.append(
                f"Structural analysis incomplete for {module.module}. See local coverage."
            )
    return snapshot
