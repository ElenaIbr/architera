"""Data models for Android and Gradle project modules."""

from pydantic import BaseModel, Field


class AndroidModule(BaseModel):
    """Represents a module discovered within an Android project.

    Stores module structure, source code metrics, and build
    configuration references for architectural analysis.
    """

    name: str
    path: str
    module_type: str | None = None

    build_file: str | None = None
    manifest_file: str | None = None

    plugins: list[str] = Field(default_factory=list)

    kotlin_file_count: int = Field(default=0, ge=0)
    java_file_count: int = Field(default=0, ge=0)

    kotlin_line_count: int = Field(default=0, ge=0)
    java_line_count: int = Field(default=0, ge=0)

    evidence: list[str] = Field(default_factory=list)
