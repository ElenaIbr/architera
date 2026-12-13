"""Data models for Android project dependencies."""

from pydantic import BaseModel, Field


class ModuleDependency(BaseModel):
    """Represents a dependency between two local Gradle modules."""

    source_module: str
    target_module: str
    configuration: str
    source_file: str


class ExternalDependency(BaseModel):
    """Represents an external dependency declared in a Gradle module.

    Supports direct dependency coordinates and version catalog aliases.
    """

    module: str
    configuration: str

    group: str | None = None
    artifact: str | None = None
    version: str | None = None

    catalog_alias: str | None = None

    source_file: str


class DependencySnapshot(BaseModel):
    """Contains discovered internal and external project dependencies."""

    module_dependencies: list[ModuleDependency] = Field(default_factory=list)

    external_dependencies: list[ExternalDependency] = Field(default_factory=list)
