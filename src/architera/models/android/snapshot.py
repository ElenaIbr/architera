"""Data models for consolidated Android project scanning results."""

from pydantic import BaseModel, Field

from architera.models.android.architecture import ArchitectureSnapshot
from architera.models.android.configuration import ConfigurationSnapshot
from architera.models.android.dependency import DependencySnapshot
from architera.models.android.module import AndroidModule
from architera.models.android.testing import TestingSnapshot
from architera.models.android.ui import UiSnapshot


class AndroidSnapshot(BaseModel):
    """Represents the architectural and technical state of an Android project.

    Combines module structure, dependencies, UI technologies,
    architectural components, testing, and build configuration.
    """

    modules: list[AndroidModule] = Field(default_factory=list)

    dependencies: DependencySnapshot
    ui: UiSnapshot
    architecture: ArchitectureSnapshot
    testing: TestingSnapshot
    configuration: ConfigurationSnapshot

    warnings: list[str] = Field(default_factory=list)
