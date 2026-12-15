"""Data models for Android architecture analysis."""

from typing import Literal

from pydantic import BaseModel, Field

from architera.models.source import SourceFact


class DependencyHint(BaseModel):
    """A possible dependency, never a resolved runtime edge."""

    owner: str
    reference: str
    line: int
    kind: str
    match: Literal["candidate", "imported", "qualified", "ambiguous", "unresolved"]
    target_module: str | None = None
    target_path: str | None = None
    indicators: list[str] = Field(default_factory=list)


class FileArchitecture(BaseModel):
    """Local observations and separately attributed Android hypotheses."""

    path: str
    status: Literal["parsed", "partial", "limited", "failed", "skipped"]
    facts: list[SourceFact] = Field(default_factory=list)
    dependencies: list[DependencyHint] = Field(default_factory=list)
    indicators: dict[str, list[str]] = Field(default_factory=dict)
    layer_hints: list[str] = Field(default_factory=list)
    limitation: str | None = None

    @property
    def package(self) -> str:
        return next((item.name for item in self.facts if item.kind == "package"), "")


class ModuleArchitectureMetrics(BaseModel):
    """Represents architectural components within a Gradle module.

    Captures evidence of architectural layers, dependency injection,
    persistence, and networking patterns.
    """

    module: str
    sources: list[FileArchitecture] = Field(default_factory=list)
    coverage: dict[str, int] = Field(default_factory=dict)
    framework_import_files: dict[str, int] = Field(default_factory=dict)
    indicator_counts: dict[str, int] = Field(default_factory=dict)

    view_model_files: list[str] = Field(default_factory=list)
    repository_files: list[str] = Field(default_factory=list)
    use_case_files: list[str] = Field(default_factory=list)
    data_source_files: list[str] = Field(default_factory=list)

    domain_model_files: list[str] = Field(default_factory=list)
    mapper_files: list[str] = Field(default_factory=list)

    dependency_injection_files: list[str] = Field(default_factory=list)
    dependency_injection_frameworks: list[str] = Field(default_factory=list)

    network_files: list[str] = Field(default_factory=list)
    database_files: list[str] = Field(default_factory=list)

    detected_layers: list[str] = Field(default_factory=list)

    evidence: list[str] = Field(default_factory=list)


class ArchitectureSnapshot(BaseModel):
    """Contains architectural analysis results across project modules."""

    modules: list[ModuleArchitectureMetrics] = Field(default_factory=list)
