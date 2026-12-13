"""Data models for Android user interface analysis."""

from pydantic import BaseModel, Field


class ModuleUiMetrics(BaseModel):
    """Represents UI technology metrics within a Gradle module.

    Captures traditional Android views and Jetpack Compose usage
    to support UI modernization planning.
    """

    module: str

    xml_layout_files: list[str] = Field(default_factory=list)
    compose_files: list[str] = Field(default_factory=list)

    activity_files: list[str] = Field(default_factory=list)
    fragment_files: list[str] = Field(default_factory=list)
    custom_view_files: list[str] = Field(default_factory=list)

    view_binding_files: list[str] = Field(default_factory=list)
    data_binding_files: list[str] = Field(default_factory=list)

    composable_count: int = Field(default=0, ge=0)

    compose_enabled: bool | None = None
    view_binding_enabled: bool | None = None
    data_binding_enabled: bool | None = None

    evidence: list[str] = Field(default_factory=list)


class UiSnapshot(BaseModel):
    """Contains UI analysis results across Android project modules."""

    modules: list[ModuleUiMetrics] = Field(default_factory=list)
