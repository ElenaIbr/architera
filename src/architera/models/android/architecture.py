"""Data models for Android architecture analysis."""

from pydantic import BaseModel, Field


class ModuleArchitectureMetrics(BaseModel):
    """Represents architectural components within a Gradle module.

    Captures evidence of architectural layers, dependency injection,
    persistence, and networking patterns.
    """

    module: str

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
