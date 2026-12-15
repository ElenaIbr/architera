"""Discovery and analysis of Android and Gradle project modules."""

import re
from collections.abc import Container
from pathlib import Path, PurePosixPath

from architera.models.android.module import AndroidModule
from architera.models.file import FileInventoryEntry

BUILD_FILENAMES = {"build.gradle", "build.gradle.kts"}

PLUGIN_PATTERN = re.compile(r"""\bid\s*\(?\s*["']([^"']+)["']""")

APPLIED_PLUGIN_PATTERN = re.compile(r"""\bapply\s+plugin:\s*["']([^"']+)["']""")

MODULE_TYPES = {
    "com.android.application": "android_application",
    "com.android.library": "android_library",
    "com.android.dynamic-feature": "android_dynamic_feature",
    "com.android.test": "android_test",
    "org.jetbrains.kotlin.multiplatform": "kotlin_multiplatform",
    "org.jetbrains.kotlin.jvm": "kotlin_jvm",
    "java-library": "java_library",
    "java": "java",
}


def extract_plugins(content: str) -> list[str]:
    """Extract explicitly declared Gradle plugin identifiers."""
    plugins = set(PLUGIN_PATTERN.findall(content))
    plugins.update(APPLIED_PLUGIN_PATTERN.findall(content))

    return sorted(plugins)


def detect_module_type(plugins: list[str]) -> str | None:
    """Determine a module type from its declared Gradle plugins."""
    for plugin, module_type in MODULE_TYPES.items():
        if plugin in plugins:
            return module_type

    return None


def discover_modules(
    inventory: list[FileInventoryEntry],
) -> dict[str, str]:
    """Discover candidate Gradle modules from their build files."""
    modules: dict[str, str] = {}

    for file in inventory:
        path = PurePosixPath(file.path)

        if path.name not in BUILD_FILENAMES:
            continue

        module_path = path.parent.as_posix()

        if module_path not in modules or path.name == "build.gradle.kts":
            modules[module_path] = file.path

    return modules


def resolve_module_name(module_path: str) -> str:
    """Convert a conventional module directory to a Gradle path."""
    if module_path == ".":
        return ":"

    return ":" + module_path.replace("/", ":")


def enclosing_module(file_path: str, module_paths: Container[str]) -> str | None:
    """Return the nearest module, including a root module when present."""
    for parent in PurePosixPath(file_path).parents:
        candidate = parent.as_posix()
        if candidate in module_paths:
            return candidate
    return None


def belongs_to_module(
    file_path: str,
    module_path: str,
    module_paths: set[str],
) -> bool:
    """Check whether a file belongs to the nearest enclosing module."""
    return enclosing_module(file_path, module_paths) == module_path


def scan_modules(
    root: Path,
    inventory: list[FileInventoryEntry],
    warnings: list[str],
) -> list[AndroidModule]:
    """Discover Gradle modules and collect their source code metrics."""
    discovered = discover_modules(inventory)
    module_paths = set(discovered)
    inventory_paths = {file.path for file in inventory}

    modules: list[AndroidModule] = []

    for module_path, build_file in sorted(discovered.items()):
        plugins: list[str] = []

        try:
            content = (root / build_file).read_text(encoding="utf-8")
            plugins = extract_plugins(content)

        except (OSError, UnicodeError) as error:
            warnings.append(f"Unable to read build file {build_file}: {error}")

        module = AndroidModule(
            name=resolve_module_name(module_path),
            path=module_path,
            module_type=detect_module_type(plugins),
            build_file=build_file,
            plugins=plugins,
            evidence=[build_file],
        )

        manifest_path = (PurePosixPath(module_path) / "src/main/AndroidManifest.xml").as_posix()

        if manifest_path in inventory_paths:
            module.manifest_file = manifest_path
            module.evidence.append(manifest_path)

        for file in inventory:
            if not belongs_to_module(file.path, module_path, module_paths):
                continue

            if file.extension == ".kt":
                module.kotlin_file_count += 1
                module.kotlin_line_count += file.line_count or 0

            elif file.extension == ".java":
                module.java_file_count += 1
                module.java_line_count += file.line_count or 0

        modules.append(module)

    return modules
