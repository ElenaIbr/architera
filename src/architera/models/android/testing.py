"""Data models for Android project testing analysis."""

from pydantic import BaseModel, Field


class ModuleTestingMetrics(BaseModel):
    """Represents testing metrics within a Gradle module.

    Captures unit tests, instrumentation tests, UI tests,
    and testing frameworks for modernization planning.
    """

    module: str

    unit_test_files: list[str] = Field(default_factory=list)
    instrumentation_test_files: list[str] = Field(default_factory=list)
    compose_test_files: list[str] = Field(default_factory=list)
    espresso_test_files: list[str] = Field(default_factory=list)

    test_frameworks: list[str] = Field(default_factory=list)

    production_file_count: int = Field(default=0, ge=0)

    coverage_percentage: float | None = Field(default=None, ge=0, le=100)

    evidence: list[str] = Field(default_factory=list)


class TestingSnapshot(BaseModel):
    """Contains testing analysis results across project modules."""

    modules: list[ModuleTestingMetrics] = Field(default_factory=list)
