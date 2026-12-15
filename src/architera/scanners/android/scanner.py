"""Orchestration of Android-specific repository scanners."""

from pathlib import Path

from architera.models.android.snapshot import AndroidSnapshot
from architera.models.file import FileInventoryEntry
from architera.scanners.android.architecture import scan_architecture
from architera.scanners.android.configuration import scan_configuration
from architera.scanners.android.dependencies import scan_dependencies
from architera.scanners.android.modules import scan_modules
from architera.scanners.android.testing import scan_testing
from architera.scanners.android.ui import scan_ui


def scan_android(
    root: Path,
    inventory: list[FileInventoryEntry],
) -> AndroidSnapshot:
    """Scan an Android project and produce a consolidated snapshot.

    Reuses the common file inventory and discovers Gradle modules
    before running specialized Android scanners.
    """
    warnings: list[str] = []

    modules = scan_modules(root, inventory, warnings)

    dependencies = scan_dependencies(root, modules, warnings)

    ui = scan_ui(root, modules, inventory, warnings, include_sources=False)

    architecture = scan_architecture(root, modules, inventory, warnings, ui=ui)

    testing = scan_testing(root, modules, inventory, warnings)

    configuration = scan_configuration(root, modules, inventory, warnings)

    return AndroidSnapshot(
        modules=modules,
        dependencies=dependencies,
        ui=ui,
        architecture=architecture,
        testing=testing,
        configuration=configuration,
        warnings=sorted(set(warnings)),
    )
